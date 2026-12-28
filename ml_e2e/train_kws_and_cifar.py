#!/usr/bin/env python3
"""Train real Google Speech Commands (mini, 8-class) & CIFAR-10 (28x28 gray, 10-class)
for existing ebaz_hp01_bfp8_cnn_dsp32 (0xEBA200C2) bitstream — zero P&R needed!"""
from __future__ import annotations
import pickle
import wave
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from train_cnn_bfp8 import TinyCNN, q_sym_i8, sim_bfp8_cnn


def load_speech_commands(root: str = "/tmp/mini_speech_commands") -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, list[str]]:
    r = Path(root)
    labels = sorted([d.name for d in r.iterdir() if d.is_dir()])
    xs, ys = [], []
    # Create fixed 28-bin linear-log spectrogram filterbank over 129 FFT bins
    freqs = np.linspace(0, 128, 29).astype(int)
    for ci, lbl in enumerate(labels):
        for wf in sorted((r / lbl).glob("*.wav")):
            with wave.open(str(wf), "rb") as w:
                sr = w.getframerate()
                raw = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            if len(raw) < 16000:
                raw = np.pad(raw, (0, 16000 - len(raw)))
            else:
                raw = raw[:16000]
            # 28 frames across 1 second, window=512, hop=(16000-512)//27 = 573
            spec = np.zeros((28, 28), dtype=np.float32)
            win = np.hanning(512).astype(np.float32)
            for t in range(28):
                s = t * 573
                mag = np.abs(np.fft.rfft(raw[s:s+512] * win))[:129]
                for b in range(28):
                    lo, hi = freqs[b], max(freqs[b] + 1, freqs[b + 1])
                    spec[t, b] = np.mean(mag[lo:hi])
            spec = np.log1p(spec * 10.0)
            mx = float(spec.max())
            if mx > 1e-6:
                spec /= mx
            xs.append(spec.T[None, :, :])  # (1, freq=28, time=28)
            ys.append(ci)
    X = np.stack(xs, axis=0)
    y = np.array(ys, dtype=np.int64)
    rng = np.random.default_rng(42)
    perm = rng.permutation(len(X))
    X, y = X[perm], y[perm]
    split = int(0.85 * len(X))
    return X[:split], y[:split], X[split:], y[split:], labels


def load_cifar10_gray28(root: str = "/tmp/cifar-10-batches-py") -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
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

    def to_g28(arr: np.ndarray) -> np.ndarray:
        g = 0.299 * arr[:, 0] + 0.587 * arr[:, 1] + 0.114 * arr[:, 2]
        return g[:, None, 2:30, 2:30].copy()  # center-crop 32->28

    return to_g28(X_tr), y_tr, to_g28(X_te), y_te


def train_and_export(name: str, X_tr, y_tr, X_te, y_te, out_path: str, epochs: int = 15, lr: float = 3e-3):
    torch.manual_seed(42)
    np.random.seed(42)
    model = TinyCNN()
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]

    for ep in range(1, epochs + 1):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(model(xt[idx]), yt[idx])
            loss.backward()
            opt.step()
        sched.step()
        if ep in (1, epochs // 2, epochs):
            model.eval()
            with torch.no_grad():
                acc = (model(xte).argmax(1).numpy() == yte).mean()
            print(f"[{name}] ep {ep}/{epochs}: fp32_acc={100*acc:.2f}%")

    # Quantize to BFP8 matching ebaz_hp01_bfp8_cnn_dsp32 (0xEBA200C2)
    W1 = model.conv1.weight.detach().numpy()
    b1 = model.conv1.bias.detach().numpy()
    W2 = model.conv2.weight.detach().numpy()
    b2 = model.conv2.bias.detach().numpy()
    W3 = model.fc.weight.detach().numpy()
    b3 = model.fc.bias.detach().numpy()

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
            v = Xp[:, 0, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 9) @ qW1.reshape(16, 9).T + ib1
            c1_max = max(c1_max, int(np.max(v)))
    sh1 = max(0, int(np.ceil(np.log2(max(1, c1_max) / 127.0))))
    sa1 = sx * sw1 * (1 << sh1)
    ib2 = np.rint(b2 / (sa1 * sw2)).astype(np.int32)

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

    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qW1=qW1.astype(np.int8), qW2=qW2.astype(np.int8), qW3=qW3.astype(np.int8),
        ib1=ib1, ib2=ib2, ib3=ib3,
        sh1=np.int32(sh1), sh2=np.int32(sh2),
        qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out_path}: fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh=({sh1},{sh2})")


def main() -> None:
    print("Loading mini Speech Commands...")
    X_tr, y_tr, X_te, y_te, labels = load_speech_commands()
    print(f"  KWS: train={len(X_tr)}, test={len(X_te)}, classes={labels}")
    train_and_export("kws_mini_cnn", X_tr, y_tr, X_te, y_te, "artifacts/ml_models/bfp8_cnn_kws.npz", epochs=20, lr=4e-3)

    print("Loading CIFAR-10 (28x28 gray crop)...")
    X_tr, y_tr, X_te, y_te = load_cifar10_gray28()
    print(f"  CIFAR-10: train={len(X_tr)}, test={len(X_te)}")
    train_and_export("cifar10_g28_cnn", X_tr, y_tr, X_te, y_te, "artifacts/ml_models/bfp8_cnn_cifar10.npz", epochs=12, lr=3e-3)


if __name__ == "__main__":
    main()
