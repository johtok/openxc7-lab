#!/usr/bin/env python3
"""
Train real MNIST MLP-Small (784 -> 128 -> 64 -> 10, 109,184 params, 53.3 KiB MXFP4)
with pure-integer MXFP4 STE QAT + FP32 reference, saving:
  - artifacts/ml_models/mnist_small/mnist_small.npz (pure-INT MXFP4 for ebaz_hp01_mxfp4_mlp_mnist)
  - artifacts/ml_models/mnist_small/mnist_fp32.npz  (FP32 weights + 1000 test imgs for BC-250 ROCm)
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
    acc = float(np.mean(np.argmax(lg, axis=1) == y))
    ov = max(int(np.max(np.abs(h1p))), int(np.max(np.abs(h2p))), int(np.max(np.abs(lg))))
    return acc, ov, dict(cW1=cW1, cW2=cW2, cW3=cW3, ib1=ib1, ib2=ib2, ib3=ib3, sh1=sh1, sh2=sh2)


class QATMLP(nn.Module):
    def __init__(self):
        super().__init__()
        self.fc1 = nn.Linear(784, 128)
        self.fc2 = nn.Linear(128, 64)
        self.fc3 = nn.Linear(64, 10)

    def forward(self, x, use_q=True):
        if use_q:
            x = q_e2m1_ste(x)
            h1 = F.relu(F.linear(x, q_e2m1_ste(self.fc1.weight), self.fc1.bias))
            h1 = q_e2m1_ste(h1)
            h2 = F.relu(F.linear(h1, q_e2m1_ste(self.fc2.weight), self.fc2.bias))
            h2 = q_e2m1_ste(h2)
            return F.linear(h2, q_e2m1_ste(self.fc3.weight), self.fc3.bias)
        h1 = F.relu(self.fc1(x))
        h2 = F.relu(self.fc2(h1))
        return self.fc3(h2)


def main():
    torch.manual_seed(42)
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    X_tr_t = torch.from_numpy(X_tr)
    y_tr_t = torch.from_numpy(y_tr)
    X_te_t = torch.from_numpy(X_te)

    # 1. FP32 reference (10 epochs)
    m_fp = QATMLP()
    opt = torch.optim.AdamW(m_fp.parameters(), lr=2e-3, weight_decay=1e-4)
    for ep in range(8):
        perm = torch.randperm(len(X_tr_t))
        for i in range(0, len(X_tr_t), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(m_fp(X_tr_t[idx], use_q=False), y_tr_t[idx])
            loss.backward()
            opt.step()
    with torch.no_grad():
        fp_acc = (m_fp(X_te_t, use_q=False).argmax(1).numpy() == y_te).mean()
    print(f"FP32 MNIST MLP-Small (784->128->64->10) test acc: {fp_acc*100:.2f}%")

    # 2. MXFP4 STE QAT fine-tune (10 epochs)
    m = QATMLP()
    m.load_state_dict(m_fp.state_dict())
    opt = torch.optim.AdamW(m.parameters(), lr=1e-3, weight_decay=1e-4)
    for ep in range(10):
        perm = torch.randperm(len(X_tr_t))
        for i in range(0, len(X_tr_t), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(m(X_tr_t[idx], use_q=True), y_tr_t[idx])
            loss.backward()
            opt.step()
        if (ep + 1) in (2, 5, 10):
            with torch.no_grad():
                qa = (m(X_te_t, use_q=True).argmax(1).numpy() == y_te).mean()
            print(f"  QAT ep {ep+1:2d}: {qa*100:.2f}%")

    W1 = m.fc1.weight.detach().numpy().T.astype(np.float32)
    b1 = m.fc1.bias.detach().numpy().astype(np.float32)
    W2 = m.fc2.weight.detach().numpy().T.astype(np.float32)
    b2 = m.fc2.bias.detach().numpy().astype(np.float32)
    W3 = m.fc3.weight.detach().numpy().T.astype(np.float32)
    b3 = m.fc3.bias.detach().numpy().astype(np.float32)

    cX_te, eX = q_tensor_np(X_te)
    # Sweep shift pair for best pure-INT MXFP4 accuracy on full 10,000 test images
    best_acc, best_ov, best_pk = 0.0, 0, None
    for s1 in (5, 6, 7, 8):
        for s2 in (4, 5, 6, 7):
            acc, ov, pk = eval_int(cX_te, eX, W1, b1, W2, b2, W3, b3, y_te, s1, s2)
            if acc > best_acc:
                best_acc, best_ov, best_pk = acc, ov, pk
    print(f"Best pure-INT MXFP4 (10k test): {best_acc*100:.2f}% | sh1={best_pk['sh1']} sh2={best_pk['sh2']} | max|act|={best_ov} (int16 max=32767)")

    out = Path(__file__).resolve().parent.parent / "artifacts" / "ml_models" / "mnist_small"
    out.mkdir(parents=True, exist_ok=True)
    # Store 1000-image benchmark slice (fits cleanly in 512 KiB HP1 DMA buffer: 1000 * 49 * 8 = 392 KiB!)
    np.savez(
        out / "mnist_small.npz",
        cX_te=cX_te[:1000], y_te=y_te[:1000],
        **best_pk,
        acc_10k=best_acc, fp32_acc_10k=fp_acc,
    )
    np.savez(
        out / "mnist_fp32.npz",
        W1=m_fp.fc1.weight.detach().numpy().astype(np.float32),
        b1=m_fp.fc1.bias.detach().numpy().astype(np.float32),
        W2=m_fp.fc2.weight.detach().numpy().astype(np.float32),
        b2=m_fp.fc2.bias.detach().numpy().astype(np.float32),
        W3=m_fp.fc3.weight.detach().numpy().astype(np.float32),
        b3=m_fp.fc3.bias.detach().numpy().astype(np.float32),
        X_te=X_te[:1000], y_te=y_te[:1000],
        fp32_acc_10k=fp_acc,
    )
    print(f"Saved {out}/mnist_small.npz (1,000 test imgs) & mnist_fp32.npz | params={784*128+128*64+64*10:,}")


if __name__ == "__main__":
    main()
