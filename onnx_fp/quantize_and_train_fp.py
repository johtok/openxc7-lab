#!/usr/bin/env python3
"""
quantize_and_train_fp.py — Phase 2: Real (NON-BNN!) neural network benchmark
for BF16 (E8M7), FP4 (E2M1), and MXFP4 (E8M0 + B x E2M1):
  1. Serving accuracy on a real 2-layer MLP (16 -> 16 -> 4, continuous Gaussian
     features, ReLU hidden layer — NOT binary!):
       FP32 ref  vs  BF16 (RNE)  vs  MXFP4 (B=16, RNE)  vs  MXFP4 (B=32, RNE)
  2. Training convergence (20 epochs, MSE loss):
       FP32 SGD  vs  BF16 SGD  vs  MXFP4+BF16-master (RNE)  vs  MXFP4+BF16-master (SR)
       vs  MXFP4+BF16-master DFA (Direct Feedback Alignment, NO W^T transpose!)
"""
from __future__ import annotations
import json
import math
import random
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "onnx_fp"))
from fp_ref import (
    bf16_to_bits, bits_to_bf16_float,
    quantize_to_mxfp4_blk, dequantize_mxfp4_blk, mxfp4_dot_blk,
)


def q_bf16(x: float) -> float:
    return bits_to_bf16_float(bf16_to_bits(x))


def q_mxfp4_vec(v: list[float], block_size: int = 16, rng: random.Random | None = None) -> list[float]:
    out = []
    for i in range(0, len(v), block_size):
        blk = v[i:i + block_size]
        u = [rng.randrange(65536) for _ in blk] if rng is not None else None
        e, c = quantize_to_mxfp4_blk(blk, rng_u=u)
        out.extend(dequantize_mxfp4_blk(e, c))
    return out


def make_continuous_dataset(n: int = 320, d_in: int = 16, n_cls: int = 4, seed: int = 123):
    rng = random.Random(seed)
    # 4 well-separated continuous Gaussian clusters in R^16
    centers = [[rng.gauss(0.0, 1.0) for _ in range(d_in)] for _ in range(n_cls)]
    data = []
    for _ in range(n):
        c = rng.randrange(n_cls)
        x = [centers[c][j] + rng.gauss(0.0, 0.95) for j in range(d_in)]
        data.append((x, c))
    return data


def matvec(W, x):
    return [sum(w * xi for w, xi in zip(row, x)) for row in W]


def train_mlp(train_data, test_data, mode: str = "fp32", epochs: int = 20, lr: float = 0.01, block_size: int = 16, seed: int = 7):
    rng = random.Random(seed)
    d_in, d_h, d_out = 16, 16, 4
    W1 = [[rng.gauss(0.0, 0.25) for _ in range(d_in)] for _ in range(d_h)]
    W2 = [[rng.gauss(0.0, 0.25) for _ in range(d_out)] for _ in range(d_h)]
    W2 = [[rng.gauss(0.0, 0.25) for _ in range(d_h)] for _ in range(d_out)]
    # Fixed random feedback matrix B for DFA (0 BRAM on FPGA via LFSR!)
    B_dfa = [[1.0 if rng.random() < 0.5 else -1.0 for _ in range(d_out)] for _ in range(d_h)]

    def eval_acc(quant_mode: str) -> float:
        ok = 0
        for x, y in test_data:
            if quant_mode == "bf16":
                xq = [q_bf16(v) for v in x]
                W1q = [[q_bf16(v) for v in r] for r in W1]
                W2q = [[q_bf16(v) for v in r] for r in W2]
            elif quant_mode.startswith("mxfp4"):
                bs = 32 if "32" in quant_mode else 16
                xq = q_mxfp4_vec(x, bs)
                W1q = [q_mxfp4_vec(r, bs) for r in W1]
                W2q = [q_mxfp4_vec(r, bs) for r in W2]
            else:
                xq, W1q, W2q = x, W1, W2
            h = [max(0.0, v) for v in matvec(W1q, xq)]
            if quant_mode == "bf16":
                h = [q_bf16(v) for v in h]
            elif quant_mode.startswith("mxfp4"):
                h = q_mxfp4_vec(h, 32 if "32" in quant_mode else 16)
            logits = matvec(W2q, h)
            if max(range(d_out), key=lambda c: logits[c]) == y:
                ok += 1
        return 100.0 * ok / len(test_data)

    for _ in range(epochs):
        for x, y in train_data:
            use_sr = mode in ("mxfp4_sr", "mxfp4_dfa_sr")
            if mode == "bf16":
                xq = [q_bf16(v) for v in x]
                W1q = [[q_bf16(v) for v in r] for r in W1]
                W2q = [[q_bf16(v) for v in r] for r in W2]
            elif mode.startswith("mxfp4"):
                r_obj = rng if use_sr else None
                xq = q_mxfp4_vec(x, block_size, r_obj)
                W1q = [q_mxfp4_vec(r, block_size, r_obj) for r in W1]
                W2q = [q_mxfp4_vec(r, block_size, r_obj) for r in W2]
            else:
                xq, W1q, W2q = x, W1, W2

            z1 = matvec(W1q, xq)
            h = [max(0.0, v) for v in z1]
            if mode == "bf16":
                h_q = [q_bf16(v) for v in h]
            elif mode.startswith("mxfp4"):
                h_q = q_mxfp4_vec(h, block_size, rng if use_sr else None)
            else:
                h_q = h
            logits = matvec(W2q, h_q)

            # MSE gradient: dL/dy = logits - one_hot(y)
            e_out = [logits[c] - (1.0 if c == y else 0.0) for c in range(d_out)]
            if mode == "bf16":
                e_out = [q_bf16(v) for v in e_out]
            elif mode.startswith("mxfp4"):
                e_out = q_mxfp4_vec(e_out, block_size, rng if use_sr else None)

            # Hidden gradient: SGD (W2^T @ e_out) vs DFA (B_dfa @ e_out, NO transpose!)
            if "dfa" in mode:
                dh = [sum(B_dfa[i][c] * e_out[c] for c in range(d_out)) * (0.25 if z1[i] > 0 else 0.0) for i in range(d_h)]
            else:
                dh = [sum(W2q[c][i] * e_out[c] for c in range(d_out)) * (1.0 if z1[i] > 0 else 0.0) for i in range(d_h)]

            # Update master weights (BF16 for BF16/MXFP4 modes, FP32 for fp32)
            for c in range(d_out):
                for i in range(d_h):
                    w = W2[c][i] - lr * e_out[c] * h_q[i]
                    W2[c][i] = q_bf16(w) if mode != "fp32" else w
            for i in range(d_h):
                for j in range(d_in):
                    w = W1[i][j] - lr * dh[i] * xq[j]
                    W1[i][j] = q_bf16(w) if mode != "fp32" else w

    return eval_acc, eval_acc(mode if mode in ("fp32", "bf16") else "mxfp4_16")


def main() -> None:
    data = make_continuous_dataset(360)
    train_d, test_d = data[:240], data[240:]

    print("=== Phase 2: Continuous (Non-BNN) 16->16->4 MLP Serving & Training Benchmark ===")
    # 1. Serving accuracy from FP32-trained model
    eval_fp32, fp32_acc = train_mlp(train_d, test_d, mode="fp32", epochs=20)
    serving = {
        "fp32": fp32_acc,
        "bf16": eval_fp32("bf16"),
        "mxfp4_b16": eval_fp32("mxfp4_16"),
        "mxfp4_b32": eval_fp32("mxfp4_32"),
    }
    print("\n1. Serving Accuracy (Post-Training Quantization on FP32 weights):")
    for k, v in serving.items():
        print(f"   {k:12s} : {v:5.1f}%")

    # 2. On-chip training convergence across formats & backward rules
    training = {}
    for m in ("fp32", "bf16", "mxfp4_rne", "mxfp4_sr", "mxfp4_dfa_sr"):
        _, acc = train_mlp(train_d, test_d, mode=m, epochs=20, block_size=16)
        training[m] = acc
    print("\n2. On-Chip Training Accuracy (20 epochs, BF16 master weights where quantized):")
    for k, v in training.items():
        print(f"   {k:14s} : {v:5.1f}%")

    out = ROOT / "results/bf16_fp4_phase2.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"serving_acc_pct": serving, "training_acc_pct": training}, indent=2))
    print(f"\nSaved -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
