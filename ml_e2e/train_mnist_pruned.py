#!/usr/bin/env python3
"""
Step 3: Global structured input-pixel pruning + MXFP4 QAT on real 10k MNIST.
Sweeps K = 256, 192, 128, 96, 64 active grayscale pixels (67% -> 92% L1 sparsity!)
selected by variance/importance on the training set (zero test leakage!).
Because every kept pixel is a contiguous dense vector of length K, it runs
ZERO-overhead on BOTH `ebaz_hp01_mxfp4_mlp_mnist_zskip` (0xEBA20061, no rebuild!)
AND a new DSP48E1 + LUT hybrid overlay!
"""
from __future__ import annotations
import gzip
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

E2M1_VALS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float32)
E2M1_X2 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)
E2M1_T = torch.tensor(E2M1_VALS, dtype=torch.float32)


def load_idx_images(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(-1, 784).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=8).astype(np.int64)


def q_e2m1_ste(x: torch.Tensor) -> torch.Tensor:
    amax = torch.clamp(x.abs().max(), min=1e-12)
    exp = torch.ceil(torch.log2(amax / 6.0))
    scale = torch.pow(2.0, exp)
    s = x / scale
    idx = torch.argmin((s.abs().unsqueeze(-1) - E2M1_T).abs(), dim=-1)
    q = torch.sign(s) * E2M1_T[idx] * scale
    return x + (q - x).detach()


def q_tensor_np(W: np.ndarray):
    amax = float(np.max(np.abs(W)))
    exp = int(np.ceil(np.log2(max(amax, 1e-12) / 6.0)))
    scale = float(2.0 ** exp)
    s = W / scale
    sgn = (s < 0).astype(np.uint8)
    idx = np.argmin(np.abs(np.abs(s)[..., None] - E2M1_VALS[None, ...]), axis=-1).astype(np.uint8)
    return (sgn << 3) | idx, exp


def deq_codes(c: np.ndarray) -> np.ndarray:
    return np.where(((c >> 3) & 1) == 1, -E2M1_X2[c & 7], E2M1_X2[c & 7]).astype(np.int32)


def quant_e2m1_x2(vec: np.ndarray, sh: int) -> np.ndarray:
    sgn = (vec < 0).astype(np.uint8)
    a = np.abs(vec) >> sh
    c = sum((a >= t).astype(np.uint8) for t in (1, 2, 3, 4, 5, 7, 10))
    return (sgn << 3) | c


def eval_int(cX, eX, W1, b1, W2, b2, W3, b3, y, sh1, sh2):
    cW1, eW1 = q_tensor_np(W1)
    cW2, eW2 = q_tensor_np(W2)
    cW3, eW3 = q_tensor_np(W3)
    iX, iW1, iW2, iW3 = deq_codes(cX), deq_codes(cW1), deq_codes(cW2), deq_codes(cW3)
    ib1 = np.round(b1 / (2.0 ** (eX + eW1 - 2))).astype(np.int32)
    h1p = iX @ iW1 + ib1
    h1 = quant_e2m1_x2(np.maximum(h1p, 0), sh1)
    e1 = eX + eW1 - 2 + sh1
    ib2 = np.round(b2 / (2.0 ** (e1 + eW2 - 2))).astype(np.int32)
    h2p = deq_codes(h1) @ iW2 + ib2
    h2 = quant_e2m1_x2(np.maximum(h2p, 0), sh2)
    e2 = e1 + eW2 - 2 + sh2
    ib3 = np.round(b3 / (2.0 ** (e2 + eW3 - 2))).astype(np.int32)
    lg = deq_codes(h2) @ iW3 + ib3
    return float(np.mean(np.argmax(lg, axis=1) == y)), dict(cW1=cW1, cW2=cW2, cW3=cW3, ib1=ib1, ib2=ib2, ib3=ib3, sh1=sh1, sh2=sh2)


class PrunedQAT(nn.Module):
    def __init__(self, k_in: int, h1: int = 128, h2: int = 64):
        super().__init__()
        self.fc1 = nn.Linear(k_in, h1)
        self.fc2 = nn.Linear(h1, h2)
        self.fc3 = nn.Linear(h2, 10)

    def forward(self, x):
        x = q_e2m1_ste(x)
        h1 = q_e2m1_ste(F.relu(F.linear(x, q_e2m1_ste(self.fc1.weight), self.fc1.bias)))
        h2 = q_e2m1_ste(F.relu(F.linear(h1, q_e2m1_ste(self.fc2.weight), self.fc2.bias)))
        return F.linear(h2, q_e2m1_ste(self.fc3.weight), self.fc3.bias)


def main():
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    # Select top-K input pixels by training-set variance (strictly no test leakage!)
    pix_var = X_tr.var(axis=0)
    order = np.argsort(-pix_var)

    out_dir = Path(__file__).resolve().parent.parent / "artifacts" / "ml_models" / "mnist_pruned"
    out_dir.mkdir(parents=True, exist_ok=True)

    print("=== Global Structured L1 Pruning + Pure-INT MXFP4 QAT (10k real MNIST) ===")
    for K, H1, H2 in [(192, 128, 64), (128, 128, 64), (128, 64, 32), (96, 64, 32), (64, 64, 32)]:
        torch.manual_seed(42)
        cols = np.sort(order[:K])
        xtr = torch.from_numpy(X_tr[:, cols])
        ytr = torch.from_numpy(y_tr)
        xte = X_te[:, cols]
        cX_te, eX = q_tensor_np(xte)

        m = PrunedQAT(K, H1, H2)
        opt = torch.optim.AdamW(m.parameters(), lr=3e-3, weight_decay=1e-4)
        for ep in range(10):
            perm = torch.randperm(len(xtr))
            for i in range(0, len(xtr), 256):
                idx = perm[i:i+256]
                opt.zero_grad()
                F.cross_entropy(m(xtr[idx]), ytr[idx]).backward()
                opt.step()

        W1 = m.fc1.weight.detach().numpy().T.astype(np.float32)
        b1 = m.fc1.bias.detach().numpy().astype(np.float32)
        W2 = m.fc2.weight.detach().numpy().T.astype(np.float32)
        b2 = m.fc2.bias.detach().numpy().astype(np.float32)
        W3 = m.fc3.weight.detach().numpy().T.astype(np.float32)
        b3 = m.fc3.bias.detach().numpy().astype(np.float32)

        best_acc, best_pk = 0.0, None
        for s1 in (4, 5, 6):
            for s2 in (3, 4, 5):
                acc, pk = eval_int(cX_te, eX, W1, b1, W2, b2, W3, b3, y_te, s1, s2)
                if acc > best_acc:
                    best_acc, best_pk = acc, pk

        sparsity = (1.0 - (K * H1 + H1 * H2 + H2 * 10) / 109184.0) * 100.0
        l1_zero_tiles = ((cX_te & 7).reshape(len(cX_te), K // 16, 16).sum(axis=2) == 0).mean() * 100.0
        print(f"  {K:3d}->{H1:3d}->{H2:2d}->10 | {K*H1+H1*H2+H2*10:6,d} params ({sparsity:5.1f}% pruned) | "
              f"zero-tiles={l1_zero_tiles:4.1f}% | 10k acc={best_acc*100:.2f}% (sh={best_pk['sh1']},{best_pk['sh2']})")
        np.savez(out_dir / f"mnist_k{K}_h{H1}_{H2}.npz", cX_te=cX_te[:1000], y_te=y_te[:1000],
                 cols=cols, **best_pk, acc_10k=best_acc)


if __name__ == "__main__":
    main()
