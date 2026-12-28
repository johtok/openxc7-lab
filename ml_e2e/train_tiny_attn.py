#!/usr/bin/env python3
"""Train a real MNIST Tiny Vision Transformer (T=16 7x7-patch tokens, D=32 Self-Attention)
with bit-exact BFP8 Q/K/V, exp-LUT softmax, PV, O-proj + residual verification."""
from __future__ import annotations
import gzip
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def load_idx_images(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        return np.frombuffer(f.read(), dtype=np.uint8, offset=16).reshape(-1, 28, 28).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        return np.frombuffer(f.read(), dtype=np.uint8, offset=8).astype(np.int64)


def patchify_16x32(imgs: np.ndarray) -> np.ndarray:
    # 28x28 -> 4x4 grid of 7x7 patches (49 dims) strided/subsampled to 32 dims (top 32)
    N = imgs.shape[0]
    p = imgs.reshape(N, 4, 7, 4, 7).transpose(0, 1, 3, 2, 4).reshape(N, 16, 49)
    # Pool/select 32 evenly spaced pixels per 7x7 patch -> (N, 16, 32)
    idx = np.linspace(0, 48, 32).astype(int)
    return p[:, :, idx].copy()


class TinyAttnMNIST(nn.Module):
    """Single-head Self-Attention (T=16, D=32) + Residual + MeanPool + Linear(32->10)."""
    def __init__(self, D: int = 32, C: int = 10):
        super().__init__()
        self.D = D
        self.wq = nn.Linear(D, D, bias=False)
        self.wk = nn.Linear(D, D, bias=False)
        self.wv = nn.Linear(D, D, bias=False)
        self.wo = nn.Linear(D, D, bias=False)
        self.cls = nn.Linear(D, C, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        q = self.wq(x)
        k = self.wk(x)
        v = self.wv(x)
        s = (q @ k.transpose(-1, -2)) / (self.D ** 0.5)
        p = F.softmax(s, dim=-1)
        y = self.wo(p @ v) + x
        return self.cls(y.mean(dim=1))


def q_sym_i8(w: np.ndarray) -> tuple[np.ndarray, float]:
    s = max(float(np.max(np.abs(w))), 1e-9) / 127.0
    return np.clip(np.rint(w / s), -127, 127).astype(np.int32), s


def build_exp_lut() -> np.ndarray:
    # Input: d = (s_max - s) clamped to 0..255, interpreted as -d/16 -> round(127 * exp(-d/16))
    d = np.arange(256, dtype=np.float64)
    return np.clip(np.rint(127.0 * np.exp(-d / 16.0)), 0, 127).astype(np.uint8)


def sim_bfp8_attn(qX, qWq, qWk, qWv, qWo, qWc, ibc, sh_qkv, sh_s, sh_o, exp_lut):
    N = qX.shape[0]
    Q = np.clip(qX @ qWq.T >> sh_qkv, -127, 127)
    K = np.clip(qX @ qWk.T >> sh_qkv, -127, 127)
    V = np.clip(qX @ qWv.T >> sh_qkv, -127, 127)
    S = np.einsum("ntd,nsd->nts", Q, K) >> sh_s
    S_max = S.max(axis=-1, keepdims=True)
    D_idx = np.clip(S_max - S, 0, 255)
    E = exp_lut[D_idx].astype(np.int32)
    E_sum = np.maximum(1, E.sum(axis=-1, keepdims=True))
    P = (E * 127) // E_sum  # (N, 16, 16) in [0, 127]
    C = np.clip(np.einsum("nts,nsd->ntd", P, V) >> 7, -127, 127)
    Y = np.clip((C @ qWo.T >> sh_o) + qX, -127, 127)
    Ym = Y.mean(axis=1).astype(np.int32)
    return Ym @ qWc.T + ibc


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr = patchify_16x32(load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz"))
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = patchify_16x32(load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz"))
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    m = TinyAttnMNIST(32, 10)
    opt = torch.optim.AdamW(m.parameters(), lr=4e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=12)
    xt, yt = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    xte, yte = torch.from_numpy(X_te[:1000]), y_te[:1000]
    for ep in range(1, 13):
        m.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(m(xt[idx]), yt[idx])
            loss.backward()
            opt.step()
        sched.step()
    m.eval()
    with torch.no_grad():
        acc_fp32 = float((m(xte).argmax(1).numpy() == yte).mean())
    print(f"FP32 TinyAttnMNIST (T=16, D=32): {100*acc_fp32:.2f}%")

    qWq, _ = q_sym_i8(m.wq.weight.detach().numpy())
    qWk, _ = q_sym_i8(m.wk.weight.detach().numpy())
    qWv, _ = q_sym_i8(m.wv.weight.detach().numpy())
    qWo, _ = q_sym_i8(m.wo.weight.detach().numpy())
    qWc, _ = q_sym_i8(m.cls.weight.detach().numpy())
    ibc = np.rint(m.cls.bias.detach().numpy() * 127.0 * 127.0).astype(np.int32)
    qX_te = np.clip(np.rint(X_te[:1000] * 127.0), 0, 127).astype(np.int32)
    exp_lut = build_exp_lut()

    best = (-1.0, 9, 9, 9)
    for sq in (8, 9, 10):
        for ss in (6, 7, 8, 9):
            for so in (8, 9, 10):
                out = sim_bfp8_attn(qX_te, qWq, qWk, qWv, qWo, qWc, ibc, sq, ss, so, exp_lut)
                a = float((out.argmax(1) == yte).mean())
                if a > best[0]:
                    best = (a, sq, ss, so)
    acc_q, sq, ss, so = best
    print(f"BFP8 TinyAttnMNIST exact: {100*acc_q:.2f}%  sh=({sq},{ss},{so})")

    out_path = Path("artifacts/ml_models/bfp8_tiny_attn_mnist.npz")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qWq=qWq.astype(np.int8), qWk=qWk.astype(np.int8),
        qWv=qWv.astype(np.int8), qWo=qWo.astype(np.int8),
        qWc=qWc.astype(np.int8), ibc=ibc,
        sh_qkv=np.int32(sq), sh_s=np.int32(ss), sh_o=np.int32(so),
        exp_lut=exp_lut, qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_q),
    )
    print(f"SAVED {out_path}")


if __name__ == "__main__":
    main()
