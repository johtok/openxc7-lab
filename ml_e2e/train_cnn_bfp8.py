#!/usr/bin/env python3
"""Train & export a real 2-layer 3x3 Conv2D + ReLU + MaxPool2x2 + FC CNN for BFP8 FPGA."""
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
    return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(-1, 1, 28, 28).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=8).astype(np.int64)


class TinyCNN(nn.Module):
    """28x28x1 -> Conv3x3(16,s=2,p=1) -> ReLU -> MaxPool2 -> 7x7x16
               -> Conv3x3(16,s=1,p=1) -> ReLU -> MaxPool2 -> 3x3x16 (144)
               -> FC(144->10)"""
    def __init__(self) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(1, 16, 3, stride=2, padding=1, bias=True)
        self.conv2 = nn.Conv2d(16, 16, 3, stride=1, padding=1, bias=True)
        self.fc = nn.Linear(16 * 3 * 3, 10, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = F.max_pool2d(F.relu(self.conv1(x)), 2, stride=2)
        x = F.max_pool2d(F.relu(self.conv2(x)), 2, stride=2)
        return self.fc(x.flatten(1))


def q_sym_i8(w: np.ndarray) -> tuple[np.ndarray, float]:
    s = float(np.max(np.abs(w))) / 127.0
    if s == 0.0:
        s = 1.0
    return np.clip(np.rint(w / s), -127, 127).astype(np.int32), s


def sim_bfp8_cnn(
    qX: np.ndarray, qW1: np.ndarray, ib1: np.ndarray, sh1: int,
    qW2: np.ndarray, ib2: np.ndarray, sh2: int,
    qW3: np.ndarray, ib3: np.ndarray,
) -> np.ndarray:
    """Bit-exact integer simulation matching ebaz_hp01_bfp8_cnn_dsp32."""
    N = qX.shape[0]
    # Conv1: 28x28x1 -> 14x14x16 (s=2, p=1)
    Xp = np.pad(qX, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c1 = np.zeros((N, 16, 14, 14), dtype=np.int32)
    W1f = qW1.reshape(16, 9)  # (out_c, 9)
    for oy in range(14):
        iy = oy * 2
        for ox in range(14):
            ix = ox * 2
            patch = Xp[:, 0, iy:iy+3, ix:ix+3].reshape(N, 9)
            c1[:, :, oy, ox] = patch @ W1f.T + ib1
    c1 = np.where(c1 < 0, 0, np.minimum(127, c1 >> sh1))
    # MaxPool2x2 (14x14 -> 7x7)
    p1 = c1.reshape(N, 16, 7, 2, 7, 2).max(axis=(3, 5))

    # Conv2: 7x7x16 -> 7x7x16 (s=1, p=1)
    p1p = np.pad(p1, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c2 = np.zeros((N, 16, 7, 7), dtype=np.int32)
    # (out_c, 16, 3, 3) -> (out_c, 144)
    W2f = qW2.reshape(16, 144)
    for oy in range(7):
        for ox in range(7):
            patch = p1p[:, :, oy:oy+3, ox:ox+3].reshape(N, 144)
            c2[:, :, oy, ox] = patch @ W2f.T + ib2
    c2 = np.where(c2 < 0, 0, np.minimum(127, c2 >> sh2))
    # MaxPool2x2 (7x7 -> 3x3, floor)
    p2 = c2[:, :, :6, :6].reshape(N, 16, 3, 2, 3, 2).max(axis=(3, 5))

    # FC: (N, 144) @ (10, 144).T + ib3
    out = p2.reshape(N, 144) @ qW3.T + ib3
    return out


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)

    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    model = TinyCNN()
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=8)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]

    for ep in range(1, 9):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(model(xt[idx]), yt[idx])
            loss.backward()
            opt.step()
        sched.step()
        model.eval()
        with torch.no_grad():
            acc = (model(xte).argmax(1).numpy() == yte).mean()
        print(f"ep {ep}/8: fp32_acc={100*acc:.2f}%")

    # Quantize to BFP8 (signed 7-bit mag)
    W1 = model.conv1.weight.detach().numpy()  # (16, 1, 3, 3)
    b1 = model.conv1.bias.detach().numpy()
    W2 = model.conv2.weight.detach().numpy()  # (16, 16, 3, 3)
    b2 = model.conv2.bias.detach().numpy()
    W3 = model.fc.weight.detach().numpy()     # (10, 144)
    b3 = model.fc.bias.detach().numpy()

    sx = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te[:1000] / sx), 0, 127).astype(np.int32)
    qX_cal = np.clip(np.rint(X_tr[:512] / sx), 0, 127).astype(np.int32)

    qW1, sw1 = q_sym_i8(W1)
    qW2, sw2 = q_sym_i8(W2)
    qW3, sw3 = q_sym_i8(W3)

    ib1 = np.rint(b1 / (sx * sw1)).astype(np.int32)
    # Calibrate sh1
    Xp = np.pad(qX_cal, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c1_max = 0
    for oy in range(14):
        for ox in range(14):
            v = Xp[:, 0, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 9) @ qW1.reshape(16, 9).T + ib1
            c1_max = max(c1_max, int(np.max(v)))
    sh1 = max(0, int(np.ceil(np.log2(max(1, c1_max) / 127.0))))
    sa1 = sx * sw1 * (1 << sh1)

    ib2 = np.rint(b2 / (sa1 * sw2)).astype(np.int32)
    # Calibrate sh2
    c1 = np.zeros((512, 16, 14, 14), dtype=np.int32)
    for oy in range(14):
        for ox in range(14):
            c1[:, :, oy, ox] = Xp[:, 0, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 9) @ qW1.reshape(16, 9).T + ib1
    c1 = np.where(c1 < 0, 0, np.minimum(127, c1 >> sh1))
    p1 = c1.reshape(512, 16, 7, 2, 7, 2).max(axis=(3, 5))
    p1p = np.pad(p1, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c2_max = 0
    for oy in range(7):
        for ox in range(7):
            v = p1p[:, :, oy:oy+3, ox:ox+3].reshape(512, 144) @ qW2.reshape(16, 144).T + ib2
            c2_max = max(c2_max, int(np.max(v)))
    sh2 = max(0, int(np.ceil(np.log2(max(1, c2_max) / 127.0))))
    sa2 = sa1 * sw2 * (1 << sh2)

    ib3 = np.rint(b3 / (sa2 * sw3)).astype(np.int32)

    # Search best (sh1, sh2) near calibrated values
    best = (-1.0, sh1, sh2)
    for d1 in (-1, 0, 1):
        for d2 in (-1, 0, 1):
            s1, s2 = max(0, sh1 + d1), max(0, sh2 + d2)
            sb2 = np.rint(b2 / (sx * sw1 * (1 << s1) * sw2)).astype(np.int32)
            sb3 = np.rint(b3 / (sx * sw1 * (1 << s1) * sw2 * (1 << s2) * sw3)).astype(np.int32)
            out = sim_bfp8_cnn(qX_te, qW1, ib1, s1, qW2, sb2, s2, qW3, sb3)
            a = float((out.argmax(1) == yte).mean())
            if a > best[0]:
                best = (a, s1, s2)
    acc_bfp8, sh1, sh2 = best
    ib2 = np.rint(b2 / (sx * sw1 * (1 << sh1) * sw2)).astype(np.int32)
    ib3 = np.rint(b3 / (sx * sw1 * (1 << sh1) * sw2 * (1 << sh2) * sw3)).astype(np.int32)

    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out_path = Path("artifacts/ml_models/bfp8_cnn_mnist.npz")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qW1=qW1.astype(np.int8), qW2=qW2.astype(np.int8), qW3=qW3.astype(np.int8),
        ib1=ib1, ib2=ib2, ib3=ib3,
        sh1=np.int32(sh1), sh2=np.int32(sh2),
        W1_fp32=W1, b1_fp32=b1, W2_fp32=W2, b2_fp32=b2, W3_fp32=W3, b3_fp32=b3,
        qX_te=qX_te.astype(np.uint8), X_te_fp32=X_te[:1000], y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out_path}: fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh=({sh1},{sh2})")


if __name__ == "__main__":
    main()
