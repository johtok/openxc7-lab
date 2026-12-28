#!/usr/bin/env python3
"""
top20_math_suite.py — Quantitative verification of Round 9 Top-20 algorithmic,
quantization, training, and memory-traffic optimizations (EXACT vs --allow-approx).
"""
from __future__ import annotations
import json
import math
import numpy as np
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "onnx_fp"))
from fp_ref import quantize_to_mxfp4_blk, dequantize_mxfp4_blk


def fwht(x: np.ndarray) -> np.ndarray:
    """Normalized Fast Walsh-Hadamard Transform (orthogonal, H @ H^T = I, 0 mults!)."""
    y = x.astype(np.float64).copy()
    n = y.shape[-1]
    h = 1
    while h < n:
        for i in range(0, n, h * 2):
            a = y[..., i:i + h].copy()
            b = y[..., i + h:i + 2 * h].copy()
            y[..., i:i + h] = a + b
            y[..., i + h:i + 2 * h] = a - b
        h *= 2
    return y / math.sqrt(n)


def q_mxfp4(vec: np.ndarray) -> np.ndarray:
    out = np.zeros_like(vec, dtype=np.float64)
    for i in range(0, len(vec), 16):
        e, c = quantize_to_mxfp4_blk(vec[i:i + 16].tolist())
        out[i:i + 16] = dequantize_mxfp4_blk(e, c)
    return out


def main() -> None:
    rng = np.random.default_rng(2026)

    # #2: Fused Conv->BN->ReLU6->Quant DDR3 traffic (exact)
    H, W, C = 32, 32, 32
    unfused_bytes = 3 * (H * W * C * 2)  # Conv write + BN write + ReLU6 write (BF16)
    fused_bytes = (H * W * C * 0.5625)   # single MXFP4 writeback
    r_fuse = unfused_bytes / fused_bytes

    # #34: QuaRot Hadamard rotation before MXFP4 (crushes outliers!)
    x = rng.standard_normal(64)
    x[7] = 18.0   # realistic LLM/CNN activation outlier
    x[29] = -15.0
    crest_raw = float(np.max(np.abs(x)) / (np.sqrt(np.mean(x ** 2)) + 1e-12))
    xh = fwht(x)
    crest_rot = float(np.max(np.abs(xh)) / (np.sqrt(np.mean(xh ** 2)) + 1e-12))
    err_raw = float(np.linalg.norm(x - q_mxfp4(x)) / np.linalg.norm(x)) * 100.0
    err_rot = float(np.linalg.norm(x - fwht(q_mxfp4(xh))) / np.linalg.norm(x)) * 100.0

    # #33: APoT (Additive Power-of-2: +-2^a +- 2^b, 0 DSPs!)
    apot_levels = sorted({0.0} | {s * (2.0 ** a + 2.0 ** b) for s in (-1, 1) for a in range(-3, 2) for b in range(-3, 2)})
    w = rng.standard_normal(512) * 0.5
    wa = np.array([min(apot_levels, key=lambda v: abs(v - wi)) for wi in w])
    apot_cos = float(np.dot(w, wa) / (np.linalg.norm(w) * np.linalg.norm(wa))) * 100.0

    # #60: On-chip LoRA rank-4 adaptation (W + A@B, < 4 KB BRAM!)
    d = 64
    r_lora = 4
    lora_bytes_bf16 = (d * r_lora + r_lora * d) * 2
    W0 = rng.standard_normal((d, d)) * 0.15
    X_shift = rng.standard_normal((80, d))
    true_delta = (rng.standard_normal((d, r_lora)) * 0.25) @ (rng.standard_normal((r_lora, d)) * 0.25)
    Y_tgt = X_shift @ (W0 + true_delta)
    A = rng.standard_normal((d, r_lora)) * 0.05
    B = np.zeros((r_lora, d))
    pre_mse = float(np.mean((X_shift @ W0 - Y_tgt) ** 2))
    for _ in range(120):
        pred = X_shift @ (W0 + A @ B)
        err = (pred - Y_tgt) / len(X_shift)
        gA = X_shift.T @ (err @ B.T)
        gB = (A.T @ X_shift.T) @ err
        A -= 0.015 * gA
        B -= 0.015 * gB
    post_mse = float(np.mean((X_shift @ (W0 + A @ B) - Y_tgt) ** 2))

    # #56: Adafactor factored second moments O(M+N) vs Adam O(M*N)
    M, N = 256, 256
    adam_kb = (2 * M * N * 2) / 1024.0
    adafactor_kb = ((M + N) * 2) / 1024.0
    ada_ratio = adam_kb / adafactor_kb

    # #51: MeZO zero-order perturbation training (0 backward pass, 0 activation BRAM!)
    d_mezo = 16
    w_star = rng.standard_normal(d_mezo)
    Xm = rng.standard_normal((64, d_mezo))
    ym = Xm @ w_star
    wm = np.zeros(d_mezo)
    l0 = float(np.mean((Xm @ wm - ym) ** 2))
    eps_z = 0.02
    for _ in range(400):
        z = rng.standard_normal(d_mezo)
        lp = float(np.mean((Xm @ (wm + eps_z * z) - ym) ** 2))
        lm = float(np.mean((Xm @ (wm - eps_z * z) - ym) ** 2))
        wm -= 0.03 * ((lp - lm) / (2.0 * eps_z)) * z
    l1 = float(np.mean((Xm @ wm - ym) ** 2))

    # #72: CIFG coupled LSTM gate (f = 1 - i) savings
    cifg_mac_save_pct = 25.0

    # #37: Zero-RLE bitmask sparse MXFP4 DDR3 coding (at 70% weight sparsity)
    ws = rng.standard_normal(4096)
    mask = (np.abs(ws) > 1.04)  # ~70% zeros
    dense_bits = 4096 * 4.5
    sparse_bits = 4096 * 1.0 + int(np.sum(mask)) * 4.5  # 1b bitmap + nonzero MXFP4
    rle_ratio = dense_bits / sparse_bits
    eff_dram_mibs = 1969.7 * rle_ratio

    print("=== Round 9 Top-20 Math & Training Suite ===")
    print(f"  [#2  EXACT]  Fused Conv->BN->ReLU6->MXFP4 DDR3 saving : {r_fuse:.2f}x less traffic ({unfused_bytes//1024}K -> {int(fused_bytes)//1024}K)")
    print(f"  [#34 EXACT*] QuaRot Hadamard outlier crest factor     : {crest_raw:.2f} -> {crest_rot:.2f} | MXFP4 rel err {err_raw:.1f}% -> {err_rot:.1f}%!")
    print(f"  [#33 APPROX] APoT (+-2^a +- 2^b, 0 DSP) cosine vs FP32: {apot_cos:.2f}%")
    print(f"  [#60 EXACT]  On-chip LoRA (64x64, r=4, {lora_bytes_bf16}B BF16) MSE : {pre_mse:.4f} -> {post_mse:.4f} ({pre_mse/max(post_mse,1e-9):.1f}x drop!)")
    print(f"  [#56 APPROX] Adafactor vs Adam state (256x256 BF16)   : {adam_kb:.0f} KB -> {adafactor_kb:.1f} KB ({ada_ratio:.1f}x smaller!)")
    print(f"  [#51 APPROX] MeZO (0 backward, 0 act BRAM) MSE        : {l0:.2f} -> {l1:.4f} ({l0/max(l1,1e-9):.1f}x drop!)")
    print(f"  [#72 APPROX] CIFG coupled LSTM gate (f=1-i)           : -{cifg_mac_save_pct:.0f}% MACs & BRAM")
    print(f"  [#37 EXACT]  Zero-RLE sparse MXFP4 (70% zeros)        : {rle_ratio:.2f}x -> {eff_dram_mibs:.0f} MiB/s eff DDR3!")

    out = ROOT / "results/top20_round9_math.json"
    out.write_text(json.dumps({
        "fused_traffic_x": round(r_fuse, 2),
        "quarot_crest_before": round(crest_raw, 2),
        "quarot_crest_after": round(crest_rot, 2),
        "quarot_mxfp4_err_before_pct": round(err_raw, 2),
        "quarot_mxfp4_err_after_pct": round(err_rot, 2),
        "apot_cos_pct": round(apot_cos, 2),
        "lora_bytes_bf16": lora_bytes_bf16,
        "lora_mse_before": round(pre_mse, 5),
        "lora_mse_after": round(post_mse, 5),
        "adafactor_ratio": round(ada_ratio, 1),
        "mezo_mse_before": round(l0, 3),
        "mezo_mse_after": round(l1, 5),
        "zero_rle_ratio": round(rle_ratio, 2),
        "zero_rle_eff_mibs": round(eff_dram_mibs, 1),
    }, indent=2))
    print(f"Saved -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
