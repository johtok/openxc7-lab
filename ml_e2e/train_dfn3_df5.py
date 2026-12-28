#!/usr/bin/env python3
"""Train DeepFilterNet3-style ERB+GRU + 5-tap Temporal Deep Filtering (DF5) FIR
and compare exact SNR gain: Input -> ERB+GRU -> ERB+GRU+DF5 (FP32 & Q1.7 int8 taps)."""
from __future__ import annotations
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F
from train_dfn3_real import gen_noisy_erb, snr_db, DFN3ERBNet


class DFN3WithDF5(nn.Module):
    def __init__(self, B: int = 32, H: int = 32):
        super().__init__()
        self.erb = DFN3ERBNet(B, H)
        self.df5 = nn.Conv1d(B, B, kernel_size=5, padding=2, groups=B, bias=False)
        nn.init.zeros_(self.df5.weight)
        with torch.no_grad():
            self.df5.weight[:, 0, 2] = 1.0

    def forward(self, x: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        g = self.erb(x)
        y = g * x
        yf = self.df5(y.transpose(1, 2)).transpose(1, 2)
        return torch.clamp(yf, 0.0, 1.0), g


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    xn_tr, xc_tr, irm_tr = gen_noisy_erb(1000, T=32, B=32, seed=42)
    xn_te, xc_te, _ = gen_noisy_erb(200, T=32, B=32, seed=123)
    in_snr = snr_db(xc_te, xn_te)

    model = DFN3WithDF5()
    opt = torch.optim.AdamW(model.parameters(), lr=4e-3, weight_decay=1e-4)
    xt = torch.from_numpy(xn_tr)
    ct = torch.from_numpy(xc_tr)
    it = torch.from_numpy(irm_tr)
    xte = torch.from_numpy(xn_te)

    for _ in range(25):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 64):
            idx = perm[i:i+64]
            opt.zero_grad()
            yf, g = model(xt[idx])
            loss = F.mse_loss(yf, ct[idx]) + 0.25 * F.mse_loss(g, it[idx])
            loss.backward()
            opt.step()

    model.eval()
    with torch.no_grad():
        yf, g = model(xte)
        erb_only = (g * xte).numpy()
        df5_fp32 = yf.numpy()

    # Quantize 5-tap DF FIR to signed Q1.7 (int8 / 127)
    w = model.df5.weight.detach().numpy()[:, 0, :]  # (32, 5)
    qw = np.clip(np.rint(w * 127.0), -127, 127).astype(np.int8)
    wf = qw.astype(np.float32) / 127.0
    # Apply quantized Q1.7 5-tap temporal FIR
    yp = np.pad(erb_only, ((0, 0), (2, 2), (0, 0)), mode="constant")
    df5_q = np.zeros_like(erb_only)
    for k in range(5):
        df5_q += yp[:, k:k+32, :] * wf[None, None, :, k]
    df5_q = np.clip(df5_q, 0.0, 1.0)

    s_erb = snr_db(xc_te, erb_only)
    s_fp32 = snr_db(xc_te, df5_fp32)
    s_q = snr_db(xc_te, df5_q)

    out = Path("artifacts/ml_models/bfp8_dfn3_df5.npz")
    out.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        out,
        df5_w_fp32=w, df5_w_q1_7=qw,
        in_snr=np.float32(in_snr),
        erb_snr=np.float32(s_erb),
        df5_fp32_snr=np.float32(s_fp32),
        df5_q1_7_snr=np.float32(s_q),
    )
    print(f"Input SNR:          {in_snr:6.2f} dB")
    print(f"ERB+GRU only:       {s_erb:6.2f} dB  (+{s_erb - in_snr:.2f} dB)")
    print(f"ERB+GRU+DF5 (FP32): {s_fp32:6.2f} dB  (+{s_fp32 - in_snr:.2f} dB)")
    print(f"ERB+GRU+DF5 (Q1.7): {s_q:6.2f} dB  (+{s_q - in_snr:.2f} dB)")
    print(f"DF5 mean taps (Q1.7): {np.round(wf.mean(axis=0), 3)}")
    print(f"SAVED {out}")


if __name__ == "__main__":
    main()
