#!/usr/bin/env python3
"""
QAT-trained SeqLSTM (T=28, F=28, H=32, C=10) closing the PTQ accuracy gap
for ebaz_hp01_bfp8_lstm_dsp32 (0xEBA200C3) without changing RTL!
"""
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ml_e2e.ebaz_bfp8_torch import BFP8Linear, BFP8LSTMCell
from ml_e2e.train_lstm_bfp8 import load_idx_images, load_idx_labels, build_luts, sim_bfp8_lstm


class QATSeqLSTM(nn.Module):
    def __init__(self, f_in: int = 28, h_dim: int = 32, n_cls: int = 10):
        super().__init__()
        self.lstm = BFP8LSTMCell(f_in, h_dim)
        self.fc = BFP8Linear(h_dim, n_cls)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.fc(self.lstm(x))


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr = load_idx_images("/tmp/mnist/train-images-idx3-ubyte.gz")
    y_tr = load_idx_labels("/tmp/mnist/train-labels-idx1-ubyte.gz")
    X_te = load_idx_images("/tmp/mnist/t10k-images-idx3-ubyte.gz")
    y_te = load_idx_labels("/tmp/mnist/t10k-labels-idx1-ubyte.gz")

    model = QATSeqLSTM(28, 32, 10)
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
        print(f"ep {ep}/10: qat_fp32_acc={100*acc:.2f}%")

    # Match exact power-of-2 gate scale: 16 * s_in * sw_g == 2^(-sh_g)
    W_cat = model.lstm.weight.detach().numpy()
    b_g = model.lstm.bias.detach().numpy()
    W_fc = model.fc.linear.weight.detach().numpy()
    b_fc = model.fc.linear.bias.detach().numpy()

    s_in = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te[:1000] / s_in), 0, 127).astype(np.uint8)
    raw_sw_g = float(np.max(np.abs(W_cat))) / 127.0
    # Snap sw_g UP to nearest exact power-of-2 divisor so Q4.4 shift has ZERO rounding error!
    sh_g = int(np.floor(np.log2(1.0 / (16.0 * s_in * raw_sw_g))))
    sw_g_exact = 1.0 / (16.0 * s_in * (1 << sh_g))
    # Ensure max(|W_cat|/sw_g_exact) <= 127
    if np.max(np.abs(W_cat)) / sw_g_exact > 127.0:
        sh_g -= 1
        sw_g_exact = 1.0 / (16.0 * s_in * (1 << sh_g))

    qWg = np.clip(np.rint(W_cat / sw_g_exact), -127, 127).astype(np.int32)
    ibg = np.rint(b_g / (s_in * sw_g_exact)).astype(np.int32)

    sw_c = float(np.max(np.abs(W_fc))) / 127.0
    qWc = np.clip(np.rint(W_fc / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(b_fc / (s_in * sw_c)).astype(np.int32)

    sig_lut, tanh_lut, tanhc_lut = build_luts()
    out = sim_bfp8_lstm(qX_te, qWg, ibg, sh_g, qWc, ibc, sig_lut, tanh_lut, tanhc_lut)
    acc_bfp8 = float((out.argmax(1) == yte).mean())

    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out_path = Path("artifacts/ml_models/bfp8_lstm_mnist.npz")
    np.savez_compressed(
        out_path,
        qWg=qWg.astype(np.int8), ibg=ibg, sh_g=np.int32(sh_g),
        qWc=qWc.astype(np.int8), ibc=ibc,
        sig_lut=sig_lut, tanh_lut=tanh_lut, tanhc_lut=tanhc_lut,
        qX_te=qX_te, X_te_fp32=X_te[:1000], y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED QAT {out_path}: qat_fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh_g={sh_g} (exact pow2 scale!)")


if __name__ == "__main__":
    main()
