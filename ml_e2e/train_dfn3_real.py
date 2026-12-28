#!/usr/bin/env python3
"""
Train & export a real DeepFilterNet3-style ERB-band Speech Denoiser (ERB Enc + GRU(H=32) + Gain Mask)
for ebaz_hp01_bfp8_dfn3_dsp32 (0xEBA200C4).
Reports real SNR improvement (dB) on noisy harmonic speech-like spectrograms (48 kHz ERB frame proxy).
"""
from __future__ import annotations
from pathlib import Path
import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F


def gen_noisy_erb(n_seq: int, T: int = 32, B: int = 32, seed: int = 42) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Generate (noisy_mag, clean_mag, ideal_ratio_mask) in [0, 1]."""
    rng = np.random.default_rng(seed)
    clean = np.zeros((n_seq, T, B), dtype=np.float32)
    noise = np.zeros((n_seq, T, B), dtype=np.float32)
    t = np.linspace(0.0, 1.0, T, dtype=np.float32)
    f = np.arange(B, dtype=np.float32)
    for i in range(n_seq):
        n_form = int(rng.integers(2, 4))
        for k in range(n_form):
            f0 = float(rng.uniform(2.0, 26.0))
            drift = float(rng.uniform(-4.0, 4.0))
            bw = float(rng.uniform(1.0, 2.2))
            rate = float(rng.uniform(1.0, 3.0))
            amp = float(rng.uniform(0.35, 0.85)) / (k + 1) ** 0.4
            env = np.clip(0.5 + 0.5 * np.sin(2 * np.pi * rate * t + rng.uniform(0, 2 * np.pi)), 0.0, 1.0)
            center = f0 + drift * t
            clean[i] += amp * np.exp(-0.5 * ((f[None, :] - center[:, None]) / bw) ** 2) * env[:, None]
        # Colored babble + white noise floor
        n_lvl = float(rng.uniform(0.10, 0.28))
        tilt = np.linspace(1.3, 0.5, B, dtype=np.float32)
        noise[i] = rng.uniform(0.0, n_lvl, size=(T, B)).astype(np.float32) * tilt[None, :]
    clean = np.clip(clean, 0.0, 1.0)
    noisy = np.clip(clean + noise, 0.0, 1.0)
    irm = np.clip(clean / (clean + noise + 1e-4), 0.0, 1.0)
    return noisy, clean, irm


def snr_db(clean: np.ndarray, est: np.ndarray) -> float:
    num = np.sum(clean ** 2)
    den = np.sum((clean - est) ** 2) + 1e-9
    return float(10.0 * np.log10(num / den))


class DFN3ERBNet(nn.Module):
    """DeepFilterNet3-style ERB gain branch: Enc(32->32)+ReLU -> GRU(32->32) -> Gain(32->32)+Sigmoid."""
    def __init__(self, B: int = 32, H: int = 32):
        super().__init__()
        self.enc = nn.Linear(B, H, bias=True)
        self.gru = nn.GRU(H, H, num_layers=1, batch_first=True)
        self.gain = nn.Linear(H, B, bias=True)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        e = F.relu(self.enc(x))
        h, _ = self.gru(e)
        return torch.sigmoid(self.gain(h))


def build_luts() -> tuple[np.ndarray, np.ndarray]:
    idx = np.arange(256, dtype=np.int32)
    sval = np.where(idx >= 128, idx - 256, idx).astype(np.float64)
    xg = sval / 16.0  # Q4.4
    sig = np.clip(np.rint(127.0 / (1.0 + np.exp(-xg))), 0, 127).astype(np.uint8)
    th = np.clip(np.rint(127.0 * np.tanh(xg)), -127, 127).astype(np.int8)
    return sig, th


def q_sym_i8(w: np.ndarray) -> tuple[np.ndarray, float]:
    s = max(float(np.max(np.abs(w))), 1e-9) / 127.0
    return np.clip(np.rint(w / s), -127, 127).astype(np.int32), s


def sim_bfp8_dfn3(
    qX: np.ndarray,
    qW_enc: np.ndarray, ib_enc: np.ndarray, sh_enc: int,
    qW_rz: np.ndarray, ib_rz: np.ndarray, sh_rz: int,
    qW_ni: np.ndarray, ib_ni: np.ndarray,
    qW_nh: np.ndarray, ib_nh: np.ndarray, sh_n: int,
    qW_g: np.ndarray, ib_g: np.ndarray, sh_g: int,
    sig_lut: np.ndarray, tanh_lut: np.ndarray,
) -> np.ndarray:
    """Bit-exact integer DFN3 ERB+GRU+Gain simulation."""
    N, T, B = qX.shape
    H = qW_enc.shape[0]
    h = np.zeros((N, H), dtype=np.int32)
    masks = np.zeros((N, T, B), dtype=np.int32)

    for t in range(T):
        xt = qX[:, t, :].astype(np.int32)
        e = np.clip((xt @ qW_enc.T + ib_enc) >> sh_enc, 0, 127)
        eh = np.concatenate([e, h], axis=1)  # (N, 64)
        zrz = np.clip((eh @ qW_rz.T + ib_rz) >> sh_rz, -128, 127) & 0xFF
        r = sig_lut[zrz[:, :H]].astype(np.int32)   # 0..127
        z = sig_lut[zrz[:, H:]].astype(np.int32)   # 0..127
        ni = e @ qW_ni.T + ib_ni
        nh = h @ qW_nh.T + ib_nh
        # Standard PyTorch GRU: n = tanh(ni + r * nh)
        n_acc = ni + ((r * nh) >> 7)
        nq = np.clip(n_acc >> sh_n, -128, 127) & 0xFF
        n = tanh_lut[nq].astype(np.int32)  # -127..127
        h = np.clip((((127 - z) * n) + (z * h)) >> 7, -127, 127)
        zg = np.clip((h @ qW_g.T + ib_g) >> sh_g, -128, 127) & 0xFF
        masks[:, t, :] = sig_lut[zg].astype(np.int32)
    return masks


def main() -> None:
    torch.manual_seed(42)
    np.random.seed(42)
    X_tr, C_tr, M_tr = gen_noisy_erb(2048, 32, 32, seed=1)
    X_te, C_te, M_te = gen_noisy_erb(256, 32, 32, seed=2)

    model = DFN3ERBNet(32, 32)
    opt = torch.optim.AdamW(model.parameters(), lr=4e-3, weight_decay=1e-4)
    xt, ct, mt = torch.from_numpy(X_tr), torch.from_numpy(C_tr), torch.from_numpy(M_tr)
    xte = torch.from_numpy(X_te)

    in_snr = snr_db(C_te, X_te)
    for ep in range(1, 13):
        model.train()
        perm = torch.randperm(len(xt))
        for i in range(0, len(xt), 64):
            idx = perm[i : i + 64]
            opt.zero_grad()
            pm = model(xt[idx])
            loss = F.mse_loss(pm * xt[idx], ct[idx]) + 0.25 * F.mse_loss(pm, mt[idx])
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 2.0)
            opt.step()
        if ep in (1, 6, 12):
            model.eval()
            with torch.no_grad():
                pm = model(xte).numpy()
            print(f"[DFN3] ep {ep:2d}/12: in_snr={in_snr:.2f} dB -> out_snr={snr_db(C_te, pm*X_te):.2f} dB (+{snr_db(C_te, pm*X_te)-in_snr:.2f} dB)")

    model.eval()
    with torch.no_grad():
        fp32_mask = model(xte).numpy()
    fp32_snr = snr_db(C_te, fp32_mask * X_te)

    # Quantize to BFP8 with exact power-of-2 Q4.4 shifts
    sx = 1.0 / 127.0
    qX_te = np.clip(np.rint(X_te / sx), 0, 127).astype(np.uint8)

    W_enc, b_enc = model.enc.weight.detach().numpy(), model.enc.bias.detach().numpy()
    qW_enc, sw_enc = q_sym_i8(W_enc)
    ib_enc = np.rint(b_enc / (sx * sw_enc)).astype(np.int32)
    e_fp = np.maximum(0.0, X_te @ W_enc.T + b_enc)
    sh_enc = max(0, int(np.ceil(np.log2(max(1.0, float(np.max(e_fp)) / (sx * sw_enc)) / 127.0))))
    se = sx * sw_enc * (1 << sh_enc)

    # GRU weights: PyTorch order is (r, z, n)
    W_ih = model.gru.weight_ih_l0.detach().numpy()
    W_hh = model.gru.weight_hh_l0.detach().numpy()
    b_ih = model.gru.bias_ih_l0.detach().numpy()
    b_hh = model.gru.bias_hh_l0.detach().numpy()
    W_rz = np.concatenate([W_ih[:64], W_hh[:64]], axis=1)
    b_rz = b_ih[:64] + b_hh[:64]
    raw_sw_rz = float(np.max(np.abs(W_rz))) / 127.0
    sh_rz = int(np.floor(np.log2(1.0 / (16.0 * se * raw_sw_rz))))
    sw_rz = 1.0 / (16.0 * se * (1 << sh_rz))
    if np.max(np.abs(W_rz)) / sw_rz > 127.0:
        sh_rz -= 1; sw_rz = 1.0 / (16.0 * se * (1 << sh_rz))
    qW_rz = np.clip(np.rint(W_rz / sw_rz), -127, 127).astype(np.int32)
    ib_rz = np.rint(b_rz / (se * sw_rz)).astype(np.int32)

    raw_sw_n = max(float(np.max(np.abs(W_ih[64:]))), float(np.max(np.abs(W_hh[64:])))) / 127.0
    sh_n = int(np.floor(np.log2(1.0 / (16.0 * se * raw_sw_n))))
    sw_n = 1.0 / (16.0 * se * (1 << sh_n))
    if max(np.max(np.abs(W_ih[64:])), np.max(np.abs(W_hh[64:]))) / sw_n > 127.0:
        sh_n -= 1; sw_n = 1.0 / (16.0 * se * (1 << sh_n))
    qW_ni = np.clip(np.rint(W_ih[64:] / sw_n), -127, 127).astype(np.int32)
    qW_nh = np.clip(np.rint(W_hh[64:] / sw_n), -127, 127).astype(np.int32)
    ib_ni = np.rint(b_ih[64:] / (se * sw_n)).astype(np.int32)
    ib_nh = np.rint(b_hh[64:] / (se * sw_n)).astype(np.int32)

    W_g, b_g = model.gain.weight.detach().numpy(), model.gain.bias.detach().numpy()
    raw_sw_g = float(np.max(np.abs(W_g))) / 127.0
    sh_g = int(np.floor(np.log2(1.0 / (16.0 * sx * raw_sw_g))))
    sw_g = 1.0 / (16.0 * sx * (1 << sh_g))
    if np.max(np.abs(W_g)) / sw_g > 127.0:
        sh_g -= 1; sw_g = 1.0 / (16.0 * sx * (1 << sh_g))
    qW_g = np.clip(np.rint(W_g / sw_g), -127, 127).astype(np.int32)
    ib_g = np.rint(b_g / (sx * sw_g)).astype(np.int32)

    sig_lut, tanh_lut = build_luts()
    bm = sim_bfp8_dfn3(
        qX_te, qW_enc, ib_enc, sh_enc,
        qW_rz, ib_rz, sh_rz,
        qW_ni, ib_ni, qW_nh, ib_nh, sh_n,
        qW_g, ib_g, sh_g, sig_lut, tanh_lut,
    )
    bfp8_snr = snr_db(C_te, (bm.astype(np.float32) / 127.0) * X_te)

    out = Path("artifacts/ml_models/bfp8_dfn3_erb_gru.npz")
    np.savez_compressed(
        out,
        qW_enc=qW_enc.astype(np.int8), ib_enc=ib_enc, sh_enc=np.int32(sh_enc),
        qW_rz=qW_rz.astype(np.int8), ib_rz=ib_rz, sh_rz=np.int32(sh_rz),
        qW_ni=qW_ni.astype(np.int8), ib_ni=ib_ni,
        qW_nh=qW_nh.astype(np.int8), ib_nh=ib_nh, sh_n=np.int32(sh_n),
        qW_g=qW_g.astype(np.int8), ib_g=ib_g, sh_g=np.int32(sh_g),
        sig_lut=sig_lut, tanh_lut=tanh_lut,
        qX_te=qX_te, C_te=C_te, X_te=X_te,
        in_snr_db=np.float32(in_snr),
        fp32_snr_db=np.float32(fp32_snr),
        bfp8_snr_db=np.float32(bfp8_snr),
    )
    print(
        f"SAVED {out}: in_snr={in_snr:.2f} dB | fp32_snr={fp32_snr:.2f} dB (+{fp32_snr-in_snr:.2f}) "
        f"| bfp8_snr={bfp8_snr:.2f} dB (+{bfp8_snr-in_snr:.2f}) | sh=({sh_enc},{sh_rz},{sh_n},{sh_g})"
    )


if __name__ == "__main__":
    main()
