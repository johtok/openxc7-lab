#!/usr/bin/env python3
"""Train QAT SeqLSTM (T=28, F=28, H=32) on real Google Speech Commands mini (8 spoken keywords)
for existing ebaz_hp01_bfp8_lstm_dsp32 (0xEBA200C3) bitstream — zero P&R needed!"""
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ml_e2e.train_kws_and_cifar import load_speech_commands
from ml_e2e.train_lstm_qat_bfp8 import QATSeqLSTM
from ml_e2e.train_lstm_bfp8 import build_luts, sim_bfp8_lstm


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr, y_tr, X_te, y_te, labels = load_speech_commands()
    # Reshape (N, 1, freq=28, time=28) -> (N, time=28, freq=28)
    X_tr = X_tr[:, 0].transpose(0, 2, 1).copy()
    X_te = X_te[:, 0].transpose(0, 2, 1).copy()
    print(f"KWS LSTM: train={len(X_tr)}, test={len(X_te)}, classes={labels}")

    model = QATSeqLSTM(28, 32, 10)
    opt = torch.optim.AdamW(model.parameters(), lr=5e-3, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=20)
    xt = torch.from_numpy(X_tr)
    yt = torch.from_numpy(y_tr)
    xte = torch.from_numpy(X_te[:1000])
    yte = y_te[:1000]

    for ep in range(1, 21):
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
        if ep in (1, 10, 20):
            model.eval()
            with torch.no_grad():
                acc = (model(xte).argmax(1).numpy() == yte).mean()
            print(f"[kws_mini_lstm] ep {ep}/20: qat_fp32_acc={100*acc:.2f}%")

    W_cat = model.lstm.weight.detach().numpy()
    b_g = model.lstm.bias.detach().numpy()
    W_fc = model.fc.linear.weight.detach().numpy()
    b_fc = model.fc.linear.bias.detach().numpy()

    s_in = 1.0 / 127.0
    sw_g_raw = max(float(np.max(np.abs(W_cat))), 1e-9) / 127.0
    sh_g = int(np.clip(np.rint(-np.log2(16.0 * s_in * sw_g_raw)), 4, 14))
    sw_g = (2.0 ** (-sh_g)) / (16.0 * s_in)

    qWg = np.clip(np.rint(W_cat / sw_g), -127, 127).astype(np.int32)
    ibg = np.rint(b_g / (s_in * sw_g)).astype(np.int32)
    sw_c = max(float(np.max(np.abs(W_fc))), 1e-9) / 127.0
    qWc = np.clip(np.rint(W_fc / sw_c), -127, 127).astype(np.int32)
    ibc = np.rint(b_fc / (s_in * sw_c)).astype(np.int32)

    qX_te = np.clip(np.rint(X_te[:1000] / s_in), 0, 127).astype(np.uint8)
    sig_lut, tanh_lut, tanhc_lut = build_luts()
    logits = sim_bfp8_lstm(qX_te.astype(np.int32), qWg, ibg, sh_g, qWc, ibc, sig_lut, tanh_lut, tanhc_lut)
    acc_bfp8 = float((logits.argmax(1) == yte).mean())
    with torch.no_grad():
        acc_fp32 = float((model(xte).argmax(1).numpy() == yte).mean())

    out_path = Path("artifacts/ml_models/bfp8_lstm_kws.npz")
    np.savez_compressed(
        out_path,
        qWg=qWg.astype(np.int8), ibg=ibg, sh_g=np.int32(sh_g),
        qWc=qWc.astype(np.int8), ibc=ibc,
        sig_lut=sig_lut, tanh_lut=tanh_lut, tanhc_lut=tanhc_lut,
        qX_te=qX_te, y_te=yte.astype(np.uint8),
        acc_fp32=np.float32(acc_fp32), acc_bfp8=np.float32(acc_bfp8),
    )
    print(f"SAVED {out_path}: qat_fp32={100*acc_fp32:.2f}%  bfp8_exact={100*acc_bfp8:.2f}%  sh_g={sh_g}")


if __name__ == "__main__":
    main()
