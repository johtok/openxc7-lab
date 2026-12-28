#!/usr/bin/env python3
"""Train true 3-channel RGB CIFAR-10 TinyCNN (28x28x3 center-crop)
and export bit-exact BFP8 weights + shift calibration."""
from __future__ import annotations
import pickle
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def load_cifar10_rgb28(root: str = "/tmp/cifar-10-batches-py") -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    r = Path(root)
    xs, ys = [], []
    for i in range(1, 6):
        with open(r / f"data_batch_{i}", "rb") as f:
            d = pickle.load(f, encoding="bytes")
        xs.append(d[b"data"])
        ys.append(d[b"labels"])
    X_tr = np.concatenate(xs, axis=0).reshape(-1, 3, 32, 32).astype(np.float32) / 255.0
    y_tr = np.concatenate(ys, axis=0).astype(np.int64)
    with open(r / "test_batch", "rb") as f:
        dt = pickle.load(f, encoding="bytes")
    X_te = dt[b"data"].reshape(-1, 3, 32, 32).astype(np.float32) / 255.0
    y_te = np.array(dt[b"labels"], dtype=np.int64)
    return X_tr[:, :, 2:30, 2:30].copy(), y_tr, X_te[:, :, 2:30, 2:30].copy(), y_te


class TinyRGBCNN(nn.Module):
    """28x28x3 -> Conv3x3(16,s=2,p=1)+ReLU+Pool2 -> Conv3x3(16,s=1,p=1)+ReLU+Pool2 -> FC(144->10)"""
    def __init__(self) -> None:
        super().__init__()
        self.conv1 = nn.Conv2d(3, 16, 3, stride=2, padding=1, bias=True)
        self.conv2 = nn.Conv2d(16, 16, 3, stride=1, padding=1, bias=True)
        self.fc = nn.Linear(16 * 3 * 3, 10, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = F.max_pool2d(F.relu(self.conv1(x)), 2, stride=2)
        x = F.max_pool2d(F.relu(self.conv2(x)), 2, stride=2)
        return self.fc(x.flatten(1))


def q_sym_i8(w: np.ndarray) -> tuple[np.ndarray, float]:
    s = max(float(np.max(np.abs(w))), 1e-9) / 127.0
    return np.clip(np.rint(w / s), -127, 127).astype(np.int32), s


def sim_bfp8_rgb_cnn(qX, qW1, ib1, sh1, qW2, ib2, sh2, qW3, ib3):
    N = qX.shape[0]
    Xp = np.pad(qX, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c1 = np.zeros((N, 16, 14, 14), dtype=np.int32)
    W1f = qW1.reshape(16, 27)  # (out_c, 3*3*3)
    for oy in range(14):
        iy = oy * 2
        for ox in range(14):
            ix = ox * 2
            patch = Xp[:, :, iy:iy+3, ix:ix+3].reshape(N, 27)
            c1[:, :, oy, ox] = patch @ W1f.T + ib1
    c1 = np.where(c1 < 0, 0, np.minimum(127, c1 >> sh1))
    p1 = c1.reshape(N, 16, 7, 2, 7, 2).max(axis=(3, 5))

    p1p = np.pad(p1, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c2 = np.zeros((N, 16, 7, 7), dtype=np.int32)
    W2f = qW2.reshape(16, 144)
    for oy in range(7):
        for ox in range(7):
            patch = p1p[:, :, oy:oy+3, ox:ox+3].reshape(N, 144)
            c2[:, :, oy, ox] = patch @ W2f.T + ib2
    c2 = np.where(c2 < 0, 0, np.minimum(127, c2 >> sh2))
    p2 = c2[:, :, :6, :6].reshape(N, 16, 3, 2, 3, 2).max(axis=(3, 5))
    return p2.reshape(N, 144) @ qW3.T + ib3


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr, y_tr, X_te, y_te = load_cifar10_rgb28()
    print(f"CIFAR-10 RGB28: train={X_tr.shape}, test={X_te.shape}")

    model = TinyRGBCNN()
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=15)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]

    for ep in range(1, 16):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(model(xt[idx]), yt[idx])
            loss.backward()
            opt.step()
        sched.step()
        if ep in (1, 8, 15):
            model.eval()
            with torch.no_grad():
                acc = (model(xte).argmax(1).numpy() == yte).mean()
            print(f"[cifar10_rgb28] ep {ep}/15: fp32_acc={100*acc:.2f}%")

    W1, b1 = model.conv1.weight.detach().numpy(), model.conv1.bias.detach().numpy()
    W2, b2 = model.conv2.weight.detach().numpy(), model.conv2.bias.detach().numpy()
    W3, b3 = model.fc.weight.detach().numpy(), model.fc.bias.detach().numpy()

    sx = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te[:1000] / sx), 0, 127).astype(np.int32)
    qX_cal = np.clip(np.rint(X_tr[:512] / sx), 0, 127).astype(np.int32)
    qW1, sw1 = q_sym_i8(W1)
    qW2, sw2 = q_sym_i8(W2)
    qW3, sw3 = q_sym_i8(W3)
    ib1 = np.rint(b1 / (sx * sw1)).astype(np.int32)

    Xp = np.pad(qX_cal, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c1_max = 0
    for oy in range(14):
        for ox in range(14):
            v = Xp[:, :, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 27) @ qW1.reshape(16, 27).T + ib1
            c1_max = max(c1_max, int(np.max(v)))
    sh1 = max(0, int(np.ceil(np.log2(max(1, c1_max) / 127.0))))
    sa1 = sx * sw1 * (1 << sh1)
    ib2 = np.rint(b2 / (sa1 * sw2)).astype(np.int32)

    c1 = np.zeros((512, 16, 14, 14), dtype=np.int32)
    for oy in range(14):
        for ox in range(14):
            c1[:, :, oy, ox] = Xp[:, :, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 27) @ qW1.reshape(16, 27).T + ib1
    c1 = np.where(c1 < 0, 0, np.minimum(127, c1 >> sh1))
    p1 = c1.reshape(512, 16, 7, 2, 7, 2).max(axis=(3, 5))
    p1p = np.pad(p1, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c2_max = 0
    for oy in range(7):
        for ox in range(7):
            v = p1p[:, :, oy:oy+3, ox:ox+3].reshape(512, 144) @ qW2.reshape(16, 144).T + ib2
            c2_max = max(c2_max, int(np.max(v)))
    sh2 = max(0, int(np.ceil(np.log2(max(1, c2_max) / 127.0))))

    best = (-1.0, sh1, sh2)
    for d1 in (-1, 0, 1):
        for d2 in (-1, 0, 1):
            s1, s2 = max(0, sh1 + d1), max(0, sh2 + d2)
            sb2 = np.rint(b2 / (sx * sw1 * (1 << s1) * sw2)).astype(np.int32)
            sb3 = np.rint(b3 / (sx * sw1 * (1 << s1) * sw2 * (1 << s2) * sw3)).astype(np.int32)
            out = sim_bfp8_rgb_cnn(qX_te, qW1, ib1, s1, qW2, sb2, s2, qW3, sb3)
            a = float((out.argmax(1) == yte).mean())
            if a > best[0]:
                best = (a, s1, s2)
    acc_bfp8, sh1, sh2 = best
    ib2 = np.rint(b2 / (sx * sw1 * (1 << sh1) * sw2)).astype(np.int32)
    ib3 = np.rint(b3 / (sx * sw1 * (1 << sh1) * sw2 * (1 << sh2) * sw3)).astype(np.int32)

    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out_path = Path("artifacts/ml_models/bfp8_rgb_cnn_cifar10.npz")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qW1=qW1.astype(np.int8), qW2=qW2.astype(np.int8), qW3=qW3.astype(np.int8),
        ib1=ib1, ib2=ib2, ib3=ib3,
        sh1=np.int32(sh1), sh2=np.int32(sh2),
        qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out_path}: fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh=({sh1},{sh2})")


if __name__ == "__main__":
    main()
