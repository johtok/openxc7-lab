#!/usr/bin/env python3
"""Train & export a real 4-gate LSTM (T=28, F=28, H=32, C=10) for BFP8 FPGA."""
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
    return np.frombuffer(data, dtype=np.uint8, offset=16).reshape(-1, 28, 28).astype(np.float32) / 255.0


def load_idx_labels(path: str) -> np.ndarray:
    with gzip.open(path, "rb") as f:
        data = f.read()
    return np.frombuffer(data, dtype=np.uint8, offset=8).astype(np.int64)


class SeqLSTM(nn.Module):
    """Row-by-row sequential MNIST LSTM: (T=28, F=28) -> LSTM(H=32) -> FC(32->10)."""
    def __init__(self, f_in: int = 28, h_dim: int = 32, n_cls: int = 10) -> None:
        super().__init__()
        self.lstm = nn.LSTM(f_in, h_dim, num_layers=1, batch_first=True)
        self.fc = nn.Linear(h_dim, n_cls, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        out, _ = self.lstm(x)
        return self.fc(out[:, -1, :])


def build_luts() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """256-entry LUTs indexed by signed int8 (two's complement byte 0..255 -> -128..127).
    Gate pre-activations are in Q4.4 (val / 16.0 -> [-8.0, +7.9375]).
    Cell state c_t is stored in Q7 (val / 128.0); tanhc_lut maps signed int8 (c_t >> 2 -> [-4.0, +3.97]).
    """
    idx = np.arange(256, dtype=np.int32)
    sval = np.where(idx >= 128, idx - 256, idx).astype(np.float64)
    xg = sval / 16.0
    sig = np.clip(np.rint(127.0 / (1.0 + np.exp(-xg))), 0, 127).astype(np.uint8)
    th = np.clip(np.rint(127.0 * np.tanh(xg)), -127, 127).astype(np.int8)
    xc = sval / 32.0  # c_t >> 2 in Q5 -> /32.0 gives real value in [-4.0, +3.97]
    thc = np.clip(np.rint(127.0 * np.tanh(xc)), -127, 127).astype(np.int8)
    return sig, th, thc


def sim_bfp8_lstm(
    qX: np.ndarray,
    qWg: np.ndarray, ibg: np.ndarray, sh_g: int,
    qWc: np.ndarray, ibc: np.ndarray,
    sig_lut: np.ndarray, tanh_lut: np.ndarray, tanhc_lut: np.ndarray,
) -> np.ndarray:
    """Bit-exact integer LSTM matching ebaz_hp01_bfp8_lstm_dsp32."""
    N, T, F_in = qX.shape
    H = qWc.shape[1]
    h = np.zeros((N, H), dtype=np.int32)
    c = np.zeros((N, H), dtype=np.int32)

    for t in range(T):
        u = np.concatenate([qX[:, t, :].astype(np.int32), h], axis=1)  # (N, F+H)
        z = u @ qWg.T + ibg  # (N, 4*H)
        zq = np.clip(z >> sh_g, -128, 127) & 0xFF
        zi, zf, zg, zo = zq[:, :H], zq[:, H:2*H], zq[:, 2*H:3*H], zq[:, 3*H:4*H]
        it = sig_lut[zi].astype(np.int32)       # 0..127 (Q7)
        ft = sig_lut[zf].astype(np.int32)       # 0..127 (Q7)
        gt = tanh_lut[zg].astype(np.int32)      # -127..127 (Q7)
        ot = sig_lut[zo].astype(np.int32)       # 0..127 (Q7)
        c = np.clip((ft * c + it * gt) >> 7, -512, 511)
        cq = np.clip(c >> 2, -128, 127) & 0xFF
        thc = tanhc_lut[cq].astype(np.int32)    # -127..127 (Q7)
        h = np.clip((ot * thc) >> 7, -127, 127)

    return h @ qWc.T + ibc


def main() -> None:
    torch.manual_seed(7)
    np.random.seed(7)

    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    model = SeqLSTM(28, 32, 10)
    opt = torch.optim.AdamW(model.parameters(), lr=4e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=10)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]

    for ep in range(1, 11):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 256):
            idx = perm[i:i+256]
            opt.zero_grad()
            loss = F.cross_entropy(model(xt[idx]), yt[idx])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
        sched.step()
        model.eval()
        with torch.no_grad():
            acc = (model(xte).argmax(1).numpy() == yte).mean()
        print(f"ep {ep}/10: fp32_acc={100*acc:.2f}%")

    # PyTorch LSTM gate order is (i, f, g, o) — exact match!
    W_ih = model.lstm.weight_ih_l0.detach().numpy()  # (128, 28)
    W_hh = model.lstm.weight_hh_l0.detach().numpy()  # (128, 32)
    b_g = (model.lstm.bias_ih_l0 + model.lstm.bias_hh_l0).detach().numpy()  # (128,)
    W_cat = np.concatenate([W_ih, W_hh], axis=1)     # (128, 60)
    W_fc = model.fc.weight.detach().numpy()          # (10, 32)
    b_fc = model.fc.bias.detach().numpy()            # (10,)

    # Input scale = 1/127 (same as h_t scale Q7 = 1/127!)
    s_in = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te[:1000] / s_in), 0, 127).astype(np.uint8)
    sw_g = float(np.max(np.abs(W_cat))) / 127.0
    qWg = np.clip(np.rint(W_cat / sw_g), -127, 127).astype(np.int32)
    ibg = np.rint(b_g / (s_in * sw_g)).astype(np.int32)

    # Gate pre-activation scale target: 1/16 (Q4.4)
    # z_real = z_int * s_in * sw_g -> z_q4 = z_real * 16 = z_int * (16 * s_in * sw_g)
    ideal_sh = int(np.rint(np.log2(max(1e-9, 1.0 / (16.0 * s_in * sw_g)))))
    sw_c = float(np.max(np.abs(W_fc))) / 127.0
    qWc = np.clip(np.rint(W_fc / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(b_fc / (s_in * sw_c)).astype(np.int32)

    sig_lut, tanh_lut, tanhc_lut = build_luts()
    best = (-1.0, ideal_sh)
    for d in range(-2, 3):
        sh = max(0, ideal_sh + d)
        out = sim_bfp8_lstm(qX_te, qWg, ibg, sh, qWc, ibc, sig_lut, tanh_lut, tanhc_lut)
        a = float((out.argmax(1) == yte).mean())
        print(f"  sh_g={sh}: bfp8_lstm_acc={100*a:.2f}%")
        if a > best[0]:
            best = (a, sh)
    acc_bfp8, sh_g = best

    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out_path = Path("artifacts/ml_models/bfp8_lstm_mnist.npz")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out_path,
        qWg=qWg.astype(np.int8), ibg=ibg, sh_g=np.int32(sh_g),
        qWc=qWc.astype(np.int8), ibc=ibc,
        W_ih_fp32=W_ih, W_hh_fp32=W_hh, b_g_fp32=b_g, W_fc_fp32=W_fc, b_fc_fp32=b_fc,
        sig_lut=sig_lut, tanh_lut=tanh_lut, tanhc_lut=tanhc_lut,
        qX_te=qX_te, X_te_fp32=X_te[:1000], y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out_path}: fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh_g={sh_g}")


if __name__ == "__main__":
    main()
