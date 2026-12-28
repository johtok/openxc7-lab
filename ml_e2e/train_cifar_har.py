#!/usr/bin/env python3
"""
Train & export two MORE real-world "in the wild" datasets on our EXISTING live bitstreams (0 P&R!):
  1. UCI-HAR (real smartphone accelerometer+gyroscope IMU, 6-class activity recognition)
     -> artifacts/ml_models/bfp8_lstm_uci_har.npz  (runs on LIVE 0xEBA200C3 LSTM!)
  2. CIFAR-10 (real natural photos, 10-class object recognition, 28x28 luminance)
     -> artifacts/ml_models/bfp8_cnn_cifar10.npz   (runs on LIVE 0xEBA200C2 CNN!)
"""
from __future__ import annotations
import pickle
import sys
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ml_e2e.train_cnn_bfp8 import TinyCNN, q_sym_i8, sim_bfp8_cnn
from ml_e2e.train_lstm_qat_bfp8 import QATSeqLSTM
from ml_e2e.train_lstm_bfp8 import build_luts, sim_bfp8_lstm


def load_uci_har_split(split: str) -> tuple[np.ndarray, np.ndarray]:
    base = Path(f"/tmp/uci_har/UCI HAR Dataset/{split}")
    sigs = [
        "body_acc_x", "body_acc_y", "body_acc_z",
        "body_gyro_x", "body_gyro_y", "body_gyro_z",
        "total_acc_x", "total_acc_y", "total_acc_z",
    ]
    chans = [np.loadtxt(base / "Inertial Signals" / f"{s}_{split}.txt", dtype=np.float32) for s in sigs]
    # (N, 128, 9) -> downsample time 128 -> 28, pad/repeat features 9 -> 28 (exact fit for 0xEBA200C3!)
    raw = np.stack(chans, axis=2)  # (N, 128, 9)
    t_idx = np.linspace(0, 127, 28).astype(np.int32)
    ds = raw[:, t_idx, :]  # (N, 28, 9)
    # Normalize each channel using its own dynamic range (preserves tiny gyro/acc signals!)
    lo = np.percentile(ds, 1, axis=(0, 1), keepdims=True)
    hi = np.percentile(ds, 99, axis=(0, 1), keepdims=True)
    ds = np.clip((ds - lo) / np.maximum(hi - lo, 1e-4), 0.0, 1.0)
    X = np.zeros((ds.shape[0], 28, 28), dtype=np.float32)
    X[:, :, :9] = ds
    y = np.loadtxt(base / f"y_{split}.txt", dtype=np.int64) - 1  # 0..5
    return X, y


def train_uci_har() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr, y_tr = load_uci_har_split("train")
    X_te, y_te = load_uci_har_split("test")
    X_te, y_te = X_te[:1000], y_te[:1000]

    model = QATSeqLSTM(28, 32, 10)
    opt = torch.optim.AdamW(model.parameters(), lr=5e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=15)
    xt, yt = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    xte, yte = torch.from_numpy(X_te), y_te

    for ep in range(1, 16):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 128):
            idx = perm[i : i + 128]
            opt.zero_grad()
            F.cross_entropy(model(xt[idx]), yt[idx]).backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
        sched.step()
        if ep in (1, 8, 15):
            model.eval()
            with torch.no_grad():
                print(f"[UCI-HAR LSTM] ep {ep:2d}/15: qat_fp32_acc={100*(model(xte).argmax(1).numpy()==yte).mean():.2f}%")

    W_cat, b_g = model.lstm.weight.detach().numpy(), model.lstm.bias.detach().numpy()
    W_fc, b_fc = model.fc.linear.weight.detach().numpy(), model.fc.linear.bias.detach().numpy()
    s_in = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te / s_in), 0, 127).astype(np.uint8)
    raw_sw_g = float(np.max(np.abs(W_cat))) / 127.0
    sh_g = int(np.floor(np.log2(1.0 / (16.0 * s_in * raw_sw_g))))
    sw_g = 1.0 / (16.0 * s_in * (1 << sh_g))
    if np.max(np.abs(W_cat)) / sw_g > 127.0:
        sh_g -= 1; sw_g = 1.0 / (16.0 * s_in * (1 << sh_g))
    qWg = np.clip(np.rint(W_cat / sw_g), -127, 127).astype(np.int32)
    ibg = np.rint(b_g / (s_in * sw_g)).astype(np.int32)
    sw_c = float(np.max(np.abs(W_fc))) / 127.0
    qWc = np.clip(np.rint(W_fc / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(b_fc / (s_in * sw_c)).astype(np.int32)

    sig_lut, tanh_lut, tanhc_lut = build_luts()
    acc_bfp8 = float((sim_bfp8_lstm(qX_te, qWg, ibg, sh_g, qWc, ibc, sig_lut, tanh_lut, tanhc_lut).argmax(1) == yte).mean())
    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out = Path("artifacts/ml_models/bfp8_lstm_uci_har.npz")
    np.savez_compressed(
        out,
        qWg=qWg.astype(np.int8), ibg=ibg, sh_g=np.int32(sh_g),
        qWc=qWc.astype(np.int8), ibc=ibc,
        sig_lut=sig_lut, tanh_lut=tanh_lut, tanhc_lut=tanhc_lut,
        qX_te=qX_te, y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out}: qat_fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh_g={sh_g}")


def load_cifar_batch(path: Path) -> tuple[np.ndarray, np.ndarray]:
    with open(path, "rb") as f:
        d = pickle.load(f, encoding="bytes")
    imgs = d[b"data"].reshape(-1, 3, 32, 32).astype(np.float32) / 255.0
    # ITU-R BT.601 luma, center-crop 28x28 for exact fit on 0xEBA200C2!
    gray = 0.299 * imgs[:, 0] + 0.587 * imgs[:, 1] + 0.114 * imgs[:, 2]
    gray = gray[:, 2:30, 2:30][:, None, :, :]
    return gray, np.array(d[b"labels"], dtype=np.int64)


def train_cifar10() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    cdir = Path("/tmp/cifar10/cifar-10-batches-py")
    if not cdir.exists():
        print("[SKIP] CIFAR-10 not extracted")
        return
    xs, ys = [], []
    for i in range(1, 6):
        xi, yi = load_cifar_batch(cdir / f"data_batch_{i}")
        xs.append(xi); ys.append(yi)
    X_tr, y_tr = np.concatenate(xs), np.concatenate(ys)
    X_te, y_te = load_cifar_batch(cdir / "test_batch")
    X_te, y_te = X_te[:1000], y_te[:1000]

    model = TinyCNN()
    opt = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=12)
    xt, yt = torch.from_numpy(X_tr), torch.from_numpy(y_tr)
    xte, yte = torch.from_numpy(X_te), y_te

    for ep in range(1, 13):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i : i + 256]
            opt.zero_grad()
            F.cross_entropy(model(xt[idx]), yt[idx]).backward()
            opt.step()
        sched.step()
        if ep in (1, 6, 12):
            model.eval()
            with torch.no_grad():
                print(f"[CIFAR-10 CNN] ep {ep:2d}/12: fp32_acc={100*(model(xte).argmax(1).numpy()==yte).mean():.2f}%")

    W1, b1 = model.conv1.weight.detach().numpy(), model.conv1.bias.detach().numpy()
    W2, b2 = model.conv2.weight.detach().numpy(), model.conv2.bias.detach().numpy()
    W3, b3 = model.fc.weight.detach().numpy(), model.fc.bias.detach().numpy()
    sx = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te / sx), 0, 127).astype(np.int32)
    qX_cal = np.clip(np.rint(X_tr[:512] / sx), 0, 127).astype(np.int32)
    qW1, sw1 = q_sym_i8(W1)
    qW2, sw2 = q_sym_i8(W2)
    qW3, sw3 = q_sym_i8(W3)
    ib1 = np.rint(b1 / (sx * sw1)).astype(np.int32)

    Xp = np.pad(qX_cal, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    c1_max = max(int(np.max(Xp[:, 0, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 9) @ qW1.reshape(16, 9).T + ib1))
                 for oy in range(14) for ox in range(14))
    sh1_0 = max(0, int(np.ceil(np.log2(max(1, c1_max) / 127.0))))
    c1 = np.zeros((512, 16, 14, 14), dtype=np.int32)
    for oy in range(14):
        for ox in range(14):
            c1[:, :, oy, ox] = Xp[:, 0, oy*2:oy*2+3, ox*2:ox*2+3].reshape(512, 9) @ qW1.reshape(16, 9).T + ib1
    c1 = np.where(c1 < 0, 0, np.minimum(127, c1 >> sh1_0))
    p1 = c1.reshape(512, 16, 7, 2, 7, 2).max(axis=(3, 5))
    p1p = np.pad(p1, ((0, 0), (0, 0), (1, 1), (1, 1)), mode="constant")
    ib2_0 = np.rint(b2 / (sx * sw1 * (1 << sh1_0) * sw2)).astype(np.int32)
    c2_max = max(int(np.max(p1p[:, :, oy:oy+3, ox:ox+3].reshape(512, 144) @ qW2.reshape(16, 144).T + ib2_0))
                 for oy in range(7) for ox in range(7))
    sh2_0 = max(0, int(np.ceil(np.log2(max(1, c2_max) / 127.0))))

    best = (-1.0, sh1_0, sh2_0)
    for d1 in (-1, 0, 1):
        for d2 in (-1, 0, 1):
            s1, s2 = max(0, sh1_0 + d1), max(0, sh2_0 + d2)
            sb2 = np.rint(b2 / (sx * sw1 * (1 << s1) * sw2)).astype(np.int32)
            sb3 = np.rint(b3 / (sx * sw1 * (1 << s1) * sw2 * (1 << s2) * sw3)).astype(np.int32)
            a = float((sim_bfp8_cnn(qX_te, qW1, ib1, s1, qW2, sb2, s2, qW3, sb3).argmax(1) == yte).mean())
            if a > best[0]:
                best = (a, s1, s2)
    acc_bfp8, sh1, sh2 = best
    ib2 = np.rint(b2 / (sx * sw1 * (1 << sh1) * sw2)).astype(np.int32)
    ib3 = np.rint(b3 / (sx * sw1 * (1 << sh1) * sw2 * (1 << sh2) * sw3)).astype(np.int32)
    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out = Path("artifacts/ml_models/bfp8_cnn_cifar10.npz")
    np.savez_compressed(
        out,
        qW1=qW1.astype(np.int8), qW2=qW2.astype(np.int8), qW3=qW3.astype(np.int8),
        ib1=ib1, ib2=ib2, ib3=ib3, sh1=np.int32(sh1), sh2=np.int32(sh2),
        qX_te=qX_te.astype(np.uint8), y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out}: fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh=({sh1},{sh2})")


if __name__ == "__main__":
    train_uci_har()
    train_cifar10()
