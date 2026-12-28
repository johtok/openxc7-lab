#!/usr/bin/env python3
"""Quick ablation: real 10k MNIST 784->128->64->10 accuracy for multi-bit grayscale inputs
with 1-bit XNOR-popcount weights (weighted bit-plane popcount, ZERO multipliers!),
plus exact 64-bit all-zero tile sparsity per bit-plane!"""
from __future__ import annotations
import gzip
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


class BinSign(torch.autograd.Function):
    @staticmethod
    def forward(ctx, x):
        ctx.save_for_backward(x)
        return torch.where(x >= 0, torch.ones_like(x), -torch.ones_like(x))

    @staticmethod
    def backward(ctx, g):
        (x,) = ctx.saved_tensors
        return g * (x.abs() <= 1.0).float()


def bin_ste(x): return BinSign.apply(x)


class BinLinear(nn.Module):
    def __init__(self, i, o):
        super().__init__()
        self.weight = nn.Parameter(torch.empty(o, i))
        nn.init.kaiming_uniform_(self.weight, a=1.0)
        self.bias = nn.Parameter(torch.zeros(o))

    def forward(self, x): return F.linear(x, bin_ste(self.weight), self.bias)


class BitPlaneMNIST(nn.Module):
    def __init__(self, bits_in: int, bin_l3: bool = False):
        super().__init__()
        self.bits_in = bits_in
        self.bin_l3 = bin_l3
        self.fc1 = BinLinear(784, 128)
        self.bn1 = nn.BatchNorm1d(128)
        self.fc2 = BinLinear(128, 64)
        self.bn2 = nn.BatchNorm1d(64)
        self.fc3 = BinLinear(64, 10) if bin_l3 else nn.Linear(64, 10)

    def forward(self, x):
        if self.bits_in == 1:
            xq = (x >= 0.25).float()
        else:
            levels = (1 << self.bits_in) - 1
            xq = torch.round(x * levels) / levels
        h1 = bin_ste(self.bn1(self.fc1(xq)))
        h2 = bin_ste(self.bn2(self.fc2(h1)))
        return self.fc3(h2)


def main():
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")
    X_tr_t, y_tr_t, X_te_t = torch.from_numpy(X_tr), torch.from_numpy(y_tr), torch.from_numpy(X_te)

    # 1. Exact 64-bit tile sparsity per bit-plane (4-bit grayscale)
    q4 = np.round(X_te * 15.0).astype(np.uint8)
    qp = np.zeros((len(X_te), 832), dtype=np.uint8)
    qp[:, :784] = q4
    print("=== 64-bit All-Zero Tile Sparsity (4-bit grayscale MNIST, 13 tiles/plane) ===")
    for b in range(4):
        bp = ((qp >> b) & 1).reshape(len(X_te), 13, 64)
        z = (bp.sum(axis=2) == 0).mean() * 100.0
        nz = (bp.sum(axis=2) > 0).sum(axis=1).mean()
        print(f"  bit-plane b{b} (weight {1<<b}): all-zero={z:5.2f}% | avg nonzero tiles={nz:.2f}/13")

    print("\n=== Accuracy Ablation (10k real MNIST, 15 epochs, 1-bit weights in L1/L2) ===")
    for bits_in, bin_l3 in [(1, True), (2, True), (4, True), (4, False), (8, False)]:
        torch.manual_seed(42)
        m = BitPlaneMNIST(bits_in=bits_in, bin_l3=bin_l3)
        opt = torch.optim.AdamW(m.parameters(), lr=5e-3)
        sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=15)
        for ep in range(15):
            m.train()
            perm = torch.randperm(len(X_tr_t))
            for i in range(0, len(X_tr_t), 256):
                idx = perm[i:i+256]
                opt.zero_grad()
                F.cross_entropy(m(X_tr_t[idx]), y_tr_t[idx]).backward()
                opt.step()
            sched.step()
            with torch.no_grad():
                for mod in (m.fc1, m.fc2):
                    mod.weight.clamp_(-1.0, 1.0)
                if bin_l3:
                    m.fc3.weight.clamp_(-1.0, 1.0)
        m.eval()
        with torch.no_grad():
            acc = (m(X_te_t).argmax(1).numpy() == y_te).mean() * 100.0
        l3_tag = "1b-L3" if bin_l3 else "FP/INT-L3"
        print(f"  {bits_in}-bit input + 1b-W1/W2 + {l3_tag:9s}: {acc:.2f}%")


if __name__ == "__main__":
    main()
