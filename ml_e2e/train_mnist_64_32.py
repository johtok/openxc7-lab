#!/usr/bin/env python3
"""Train full-784 MNIST MLPs for native BF16 (784->64->32->10, 0xEBA200C9)
and native FP32 (784->32->16->10, 0xEBA200CA) overlays on XC7Z010."""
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


class MLP(nn.Module):
    def __init__(self, h1: int, h2: int):
        super().__init__()
        self.fc1 = nn.Linear(784, h1)
        self.fc2 = nn.Linear(h1, h2)
        self.fc3 = nn.Linear(h2, 10)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.fc3(F.relu(self.fc2(F.relu(self.fc1(x)))))


def train_and_save(h1: int, h2: int, out_path: str, X_tr, y_tr, X_te, y_te, epochs: int = 12):
    torch.manual_seed(42)
    np.random.seed(42)
    m = MLP(h1, h2)
    opt = torch.optim.AdamW(m.parameters(), lr=3e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]
    for ep in range(1, epochs + 1):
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
        acc_1k = float((m(xte).argmax(1).numpy() == yte).mean())
        acc_10k = float((m(torch.from_numpy(X_te)).argmax(1).numpy() == y_te).mean())
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        W1=m.fc1.weight.detach().numpy(), b1=m.fc1.bias.detach().numpy(),
        W2=m.fc2.weight.detach().numpy(), b2=m.fc2.bias.detach().numpy(),
        W3=m.fc3.weight.detach().numpy(), b3=m.fc3.bias.detach().numpy(),
        X_te=X_te[:1000], y_te=yte.astype(np.uint8),
        acc_1k=np.float32(acc_1k), acc_10k=np.float32(acc_10k),
    )
    print(f"SAVED {out_path} (784->{h1}->{h2}->10): acc_1k={100*acc_1k:.2f}%  acc_10k={100*acc_10k:.2f}%")


def main() -> None:
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")
    train_and_save(64, 32, "artifacts/ml_models/mnist_bf16_64_32.npz", X_tr, y_tr, X_te, y_te)
    train_and_save(32, 16, "artifacts/ml_models/mnist_fp32_32_16.npz", X_tr, y_tr, X_te, y_te)


if __name__ == "__main__":
    main()
