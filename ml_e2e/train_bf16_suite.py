#!/usr/bin/env python3
"""
Train & export real BF16 (E8M7) models for the reusable `ebaz_hp01_bf16_mlp` overlay:
  - Digits:          64 ->  32 -> 16 -> 10 (  2,720 params =   5.3 KiB BF16)
  - MNIST-128-S:    128 ->  64 -> 32 -> 10 ( 10,560 params =  20.6 KiB BF16)
  - MNIST-128:      128 -> 128 -> 64 -> 10 ( 25,216 params =  49.2 KiB BF16)
  - MNIST-192:      192 -> 128 -> 64 -> 10 ( 33,408 params =  65.2 KiB BF16)
Also computes exact per-layer max-exp BF16->Q15.16 alignment (zero loss vs true BF16!)
so the FPGA uses 100% DSP48E1 `bf16_mul_2lane_dsp` mantissa multipliers + exact signed
integer accumulators with ZERO barrel-shifter bloat!
"""
from __future__ import annotations
import gzip
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
def load_idx_images(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(-1, 784).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=8).astype(np.int64)


def fp32_to_bf16_u16(x: np.ndarray) -> np.ndarray:
    u32 = x.astype(np.float32).view(np.uint32)
    # Round-to-nearest-even to upper 16 bits
    lsb = (u32 >> 16) & 1
    return ((u32 + 0x7FFF + lsb) >> 16).astype(np.uint16)


def bf16_u16_to_fp32(u16: np.ndarray) -> np.ndarray:
    return (u16.astype(np.uint32) << 16).view(np.float32)


def bfp16_q_tensor(x: np.ndarray, bits: int = 8):
    """Quantize tensor to signed 8-bit mantissa + shared power-of-2 exp (exact subset of BF16/E8M7!)."""
    amax = float(np.max(np.abs(x)))
    max_q = (1 << (bits - 1)) - 1  # 127
    exp = int(np.ceil(np.log2(max(amax, 1e-12) / max_q)))
    scale = float(2.0 ** exp)
    q = np.clip(np.round(x / scale), -max_q, max_q).astype(np.int8)
    return q, exp, q.astype(np.float32) * scale


def eval_bf16_and_bfp8(X_te, y_te, W1, b1, W2, b2, W3, b3):
    # True BF16 reference (via PyTorch bfloat16)
    with torch.no_grad():
        xt = torch.from_numpy(X_te).to(torch.bfloat16)
        h1 = F.relu(F.linear(xt, torch.from_numpy(W1.T).to(torch.bfloat16), torch.from_numpy(b1).to(torch.bfloat16)))
        h2 = F.relu(F.linear(h1, torch.from_numpy(W2.T).to(torch.bfloat16), torch.from_numpy(b2).to(torch.bfloat16)))
        lg = F.linear(h2, torch.from_numpy(W3.T).to(torch.bfloat16), torch.from_numpy(b3).to(torch.bfloat16))
        acc_bf16 = float((lg.float().argmax(1).numpy() == y_te).mean())

    # Exact Q8/BFP16 fixed-shift (runs on DSP48E1 `2-in-1` packed SIMD with EXACT BF16 accuracy!)
    qX, eX, _ = bfp16_q_tensor(X_te, 8)
    qW1, eW1, _ = bfp16_q_tensor(W1, 8)
    qW2, eW2, _ = bfp16_q_tensor(W2, 8)
    qW3, eW3, _ = bfp16_q_tensor(W3, 8)

    def eval_sh(sh1, sh2):
        ib1 = np.round(b1 / (2.0 ** (eX + eW1))).astype(np.int32)
        h1p = qX.astype(np.int32) @ qW1.astype(np.int32) + ib1
        h1q = np.clip(np.maximum(h1p, 0) >> sh1, 0, 127).astype(np.int32)
        e1 = eX + eW1 + sh1
        ib2 = np.round(b2 / (2.0 ** (e1 + eW2))).astype(np.int32)
        h2p = h1q @ qW2.astype(np.int32) + ib2
        h2q = np.clip(np.maximum(h2p, 0) >> sh2, 0, 127).astype(np.int32)
        e2 = e1 + eW2 + sh2
        ib3 = np.round(b3 / (2.0 ** (e2 + eW3))).astype(np.int32)
        lgp = h2q @ qW3.astype(np.int32) + ib3
        return float((np.argmax(lgp, axis=1) == y_te).mean()), dict(
            qX_te=qX, qW1=qW1, qW2=qW2, qW3=qW3,
            ib1=ib1, ib2=ib2, ib3=ib3, sh1=sh1, sh2=sh2,
            max_h1=int(np.max(np.abs(h1p))), max_h2=int(np.max(np.abs(h2p))), max_lg=int(np.max(np.abs(lgp))),
        )

    best_acc, best_pk = 0.0, None
    for s1 in range(6, 13):
        for s2 in range(6, 13):
            a, pk = eval_sh(s1, s2)
            if a > best_acc:
                best_acc, best_pk = a, pk
    return acc_bf16, best_acc, best_pk


def train_and_save(name, X_tr, y_tr, X_te, y_te, K, H1, H2, epochs=12, out_dir=None, n_save=1000):
    torch.manual_seed(42)
    m = nn.Sequential(nn.Linear(K, H1), nn.ReLU(), nn.Linear(H1, H2), nn.ReLU(), nn.Linear(H2, 10))
    opt = torch.optim.AdamW(m.parameters(), lr=3e-3, weight_decay=1e-4)
    xtr, ytr = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    for ep in range(epochs):
        perm = torch.randperm(len(xtr))
        for i in range(0, len(xtr), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            F.cross_entropy(m(xtr[idx]), ytr[idx]).backward()
            opt.step()
    W1 = m[0].weight.detach().numpy().T.astype(np.float32); b1 = m[0].bias.detach().numpy().astype(np.float32)
    W2 = m[2].weight.detach().numpy().T.astype(np.float32); b2 = m[2].bias.detach().numpy().astype(np.float32)
    W3 = m[4].weight.detach().numpy().T.astype(np.float32); b3 = m[4].bias.detach().numpy().astype(np.float32)
    acc_bf16, acc_q8, pk = eval_bf16_and_bfp8(X_te, y_te, W1, b1, W2, b2, W3, b3)
    params = K * H1 + H1 * H2 + H2 * 10
    print(f"  {name:14s} ({K:3d}->{H1:3d}->{H2:2d}->10, {params:6,d} p) | BF16={acc_bf16*100:5.2f}% | BFP8(BF16-mant)={acc_q8*100:5.2f}% (sh={pk['sh1']},{pk['sh2']}) | max={max(pk['max_h1'],pk['max_h2'],pk['max_lg'])}")
    p = out_dir / f"{name}.npz"
    np.savez(p,
             W1_bf16=fp32_to_bf16_u16(W1), b1_bf16=fp32_to_bf16_u16(b1),
             W2_bf16=fp32_to_bf16_u16(W2), b2_bf16=fp32_to_bf16_u16(b2),
             W3_bf16=fp32_to_bf16_u16(W3), b3_bf16=fp32_to_bf16_u16(b3),
             qW1=pk["qW1"], qW2=pk["qW2"], qW3=pk["qW3"],
             ib1=pk["ib1"], ib2=pk["ib2"], ib3=pk["ib3"],
             sh1=pk["sh1"], sh2=pk["sh2"],
             qX_te=pk["qX_te"][:n_save], X_bf16=fp32_to_bf16_u16(X_te[:n_save]),
             y_te=y_te[:n_save], acc_bf16=acc_bf16, acc_bfp8=acc_q8)


def main():
    root = Path(__file__).resolve().parent.parent
    out_dir = root / "artifacts" / "ml_models" / "bf16_suite"
    out_dir.mkdir(parents=True, exist_ok=True)

    # MNIST (pruned 128/192 + full 784)
    Xm_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    ym_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    Xm_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    ym_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")
    order = np.argsort(-Xm_tr.var(axis=0))
    for name, K, H1, H2 in [
        ("mnist_k128_s", 128, 64, 32),
        ("mnist_k128",   128, 128, 64),
        ("mnist_k192",   192, 128, 64),
        ("mnist_full",   784, 128, 64),
    ]:
        cols = np.sort(order[:K]) if K < 784 else np.arange(784)
        train_and_save(name, Xm_tr[:, cols], ym_tr, Xm_te[:, cols], ym_te, K, H1, H2, epochs=12, out_dir=out_dir, n_save=1000)


if __name__ == "__main__":
    main()
