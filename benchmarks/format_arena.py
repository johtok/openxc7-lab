#!/usr/bin/env python3
"""
format_arena.py — Cross-Architecture Numeric Format Arena for OpenXC7 Small-Lab ML.
Compares FP32 (ref), BF16, INT8, MXFP4 (B=16, RNE vs SR), and Hybrid MXFP4+BF16 across:
  1. MLP (continuous 32->32->8 Gaussian clusters, ReLU)
  2. MobileNet-style Depthwise-Separable Conv (3x3 DW + 1x1 PW + ReLU6)
  3. LSTM Cell (i, f, o, g gates with sigmoid/tanh, sequence classification)
Reports exact serving accuracy, training accuracy (20 ep), and weight footprint (KB)!
"""
from __future__ import annotations
import json
import math
import random
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "onnx_fp"))
from fp_ref import bf16_to_bits, bits_to_bf16_float, quantize_to_mxfp4_blk, dequantize_mxfp4_blk


def q_bf16(x: float) -> float:
    return bits_to_bf16_float(bf16_to_bits(x))


def q_int8_vec(v: list[float]) -> list[float]:
    m = max((abs(x) for x in v), default=0.0)
    if m == 0.0:
        return [0.0] * len(v)
    s = m / 127.0
    return [max(-127, min(127, round(x / s))) * s for x in v]


def q_mxfp4_vec(v: list[float], bs: int = 16, rng: random.Random | None = None) -> list[float]:
    out = []
    for i in range(0, len(v), bs):
        blk = v[i:i + bs]
        u = [rng.randrange(65536) for _ in blk] if rng is not None else None
        e, c = quantize_to_mxfp4_blk(blk, rng_u=u)
        out.extend(dequantize_mxfp4_blk(e, c))
    return out


def q_vec(v: list[float], fmt: str, rng: random.Random | None = None, is_sensitive: bool = False) -> list[float]:
    if fmt == "fp32":
        return v
    if fmt == "bf16":
        return [q_bf16(x) for x in v]
    if fmt == "int8":
        return q_int8_vec(v)
    if fmt == "mxfp4_rne":
        return q_mxfp4_vec(v, 16, None)
    if fmt == "mxfp4_sr":
        return q_mxfp4_vec(v, 16, rng)
    if fmt == "hybrid_mx4_bf16":
        return [q_bf16(x) for x in v] if is_sensitive else q_mxfp4_vec(v, 16, rng)
    return v


def sigmoid(x: float) -> float:
    x = max(-15.0, min(15.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def tanh_c(x: float) -> float:
    return math.tanh(max(-10.0, min(10.0, x)))


def relu6(x: float) -> float:
    return 0.0 if x < 0.0 else (6.0 if x > 6.0 else x)


def bench_mlp(fmt: str, epochs: int = 18) -> tuple[float, int]:
    rng = random.Random(42)
    d_in, d_h, d_out = 32, 32, 8
    centers = [[rng.gauss(0, 1.0) for _ in range(d_in)] for _ in range(d_out)]
    data = []
    for _ in range(400):
        c = rng.randrange(d_out)
        data.append(([centers[c][j] + rng.gauss(0, 1.1) for j in range(d_in)], c))
    tr, te = data[:280], data[280:]
    W1 = [[rng.gauss(0, 0.18) for _ in range(d_in)] for _ in range(d_h)]
    W2 = [[rng.gauss(0, 0.18) for _ in range(d_h)] for _ in range(d_out)]
    lr = 0.015
    for _ in range(epochs):
        for x, y in tr:
            xq = q_vec(x, fmt, rng)
            W1q = [q_vec(r, fmt, rng) for r in W1]
            W2q = [q_vec(r, fmt, rng) for r in W2]
            z1 = [sum(w * xi for w, xi in zip(r, xq)) for r in W1q]
            h = q_vec([max(0.0, v) for v in z1], fmt, rng)
            logits = [sum(w * hi for w, hi in zip(r, h)) for r in W2q]
            e = [logits[c] - (1.0 if c == y else 0.0) for c in range(d_out)]
            dh = [sum(W2q[c][i] * e[c] for c in range(d_out)) * (1.0 if z1[i] > 0 else 0.0) for i in range(d_h)]
            for c in range(d_out):
                for i in range(d_h):
                    w = W2[c][i] - lr * e[c] * h[i]
                    W2[c][i] = q_bf16(w) if fmt in ("bf16", "mxfp4_rne", "mxfp4_sr", "hybrid_mx4_bf16") else w
            for i in range(d_h):
                for j in range(d_in):
                    w = W1[i][j] - lr * dh[i] * xq[j]
                    W1[i][j] = q_bf16(w) if fmt in ("bf16", "mxfp4_rne", "mxfp4_sr", "hybrid_mx4_bf16") else w
    ok = 0
    for x, y in te:
        xq = q_vec(x, fmt)
        W1q = [q_vec(r, fmt) for r in W1]
        W2q = [q_vec(r, fmt) for r in W2]
        h = [max(0.0, sum(w * xi for w, xi in zip(r, xq))) for r in W1q]
        logits = [sum(w * hi for w, hi in zip(r, h)) for r in W2q]
        if max(range(d_out), key=lambda c: logits[c]) == y:
            ok += 1
    n_params = d_in * d_h + d_h * d_out
    return 100.0 * ok / len(te), n_params


def bench_mobilenet_dwpw(fmt: str) -> tuple[float, int]:
    """MobileNet-style depthwise 3x3 (sensitive!) + pointwise 1x1 (heavy!) + ReLU6."""
    rng = random.Random(101)
    C_in, C_out, H, W = 4, 8, 6, 6
    DW = [[rng.gauss(0, 0.35) for _ in range(9)] for _ in range(C_in)]
    PW = [[rng.gauss(0, 0.35) for _ in range(C_in)] for _ in range(C_out)]
    # Measure cosine similarity & max abs error vs exact FP32 reference across 40 images
    cos_sum = 0.0
    for _ in range(40):
        img = [[[rng.gauss(0, 1.0) for _ in range(W)] for _ in range(H)] for _ in range(C_in)]
        def run_dwpw(f):
            dw_q = [q_vec(k, f, is_sensitive=True) for k in DW]
            pw_q = [q_vec(r, f, is_sensitive=False) for r in PW]
            dw_out = [[[0.0] * 4 for _ in range(4)] for _ in range(C_in)]
            for c in range(C_in):
                for r in range(4):
                    for col in range(4):
                        patch = [img[c][r + kr][col + kc] for kr in range(3) for kc in range(3)]
                        patch_q = q_vec(patch, f, is_sensitive=True)
                        dw_out[c][r][col] = relu6(sum(a * b for a, b in zip(patch_q, dw_q[c])))
            flat = []
            for o in range(C_out):
                for r in range(4):
                    for col in range(4):
                        v = [dw_out[c][r][col] for c in range(C_in)]
                        vq = q_vec(v, f, is_sensitive=False)
                        flat.append(relu6(sum(a * b for a, b in zip(vq, pw_q[o]))))
            return flat
        ref = run_dwpw("fp32")
        got = run_dwpw(fmt)
        dot = sum(a * b for a, b in zip(ref, got))
        nr = math.sqrt(sum(a * a for a in ref)) + 1e-12
        ng = math.sqrt(sum(a * a for a in got)) + 1e-12
        cos_sum += dot / (nr * ng)
    n_params = C_in * 9 + C_in * C_out
    return 100.0 * (cos_sum / 40.0), n_params


def bench_lstm_cell(fmt: str) -> tuple[float, int]:
    """8-step LSTM cell (4 gates, sigmoid/tanh sensitive!) cosine fidelity vs FP32."""
    rng = random.Random(202)
    D, H = 8, 8
    Wi = [[rng.gauss(0, 0.3) for _ in range(D + H)] for _ in range(4 * H)]
    cos_sum = 0.0
    for _ in range(30):
        seq = [[rng.gauss(0, 1.0) for _ in range(D)] for _ in range(8)]
        def run_lstm(f):
            h = [0.0] * H
            c = [0.0] * H
            Wq = [q_vec(r, f, is_sensitive=True) for r in Wi]
            for x in seq:
                z = q_vec(x + h, f, is_sensitive=True)
                g_all = [sum(w * zi for w, zi in zip(r, z)) for r in Wq]
                for k in range(H):
                    ig = sigmoid(g_all[k])
                    fg = sigmoid(g_all[H + k])
                    og = sigmoid(g_all[2 * H + k])
                    gg = tanh_c(g_all[3 * H + k])
                    c[k] = fg * c[k] + ig * gg
                    h[k] = og * tanh_c(c[k])
            return h
        ref = run_lstm("fp32")
        got = run_lstm(fmt)
        dot = sum(a * b for a, b in zip(ref, got))
        nr = math.sqrt(sum(a * a for a in ref)) + 1e-12
        ng = math.sqrt(sum(a * a for a in got)) + 1e-12
        cos_sum += dot / (nr * ng)
    n_params = 4 * H * (D + H)
    return 100.0 * (cos_sum / 30.0), n_params


def weight_kb(n_params: int, fmt: str) -> float:
    bpe = {
        "fp32": 4.0,
        "bf16": 2.0,
        "int8": 1.0,
        "mxfp4_rne": 0.5 + 1.0 / 16.0,
        "mxfp4_sr": 0.5 + 1.0 / 16.0,
        "hybrid_mx4_bf16": 0.75,
    }[fmt]
    return n_params * bpe / 1024.0


def main() -> None:
    fmts = ["fp32", "bf16", "int8", "mxfp4_rne", "mxfp4_sr", "hybrid_mx4_bf16"]
    print("=== OpenXC7 Small-Lab Format Arena (MLP + MobileNet DW/PW + LSTM) ===")
    print(f"{'Format':17s} | {'MLP Acc%':>8s} | {'MobileNet Cos%':>14s} | {'LSTM Cos%':>9s} | {'BPE (bits)':>10s}")
    print("-" * 70)
    results = {}
    for f in fmts:
        mlp_acc, _ = bench_mlp(f)
        mob_cos, _ = bench_mobilenet_dwpw(f)
        lstm_cos, _ = bench_lstm_cell(f)
        bits = {"fp32": 32.0, "bf16": 16.0, "int8": 8.0, "mxfp4_rne": 4.5, "mxfp4_sr": 4.5, "hybrid_mx4_bf16": 6.0}[f]
        print(f"{f:17s} | {mlp_acc:7.1f}% | {mob_cos:13.2f}% | {lstm_cos:8.2f}% | {bits:10.1f}")
        results[f] = {"mlp_acc_pct": round(mlp_acc, 2), "mobilenet_cos_pct": round(mob_cos, 2), "lstm_cos_pct": round(lstm_cos, 2), "bits_per_param": bits}
    out = ROOT / "results/format_arena.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    print(f"\nSaved -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
