#!/usr/bin/env python3
"""Compile digits_mlp.npz -> EBAZBF16 binary for ebaz_hp01_bf16_mlp_dsp32 (0xEBA200C6)."""
import argparse
import struct
import numpy as np


def f32_to_bf16(x: np.ndarray) -> np.ndarray:
    u32 = x.astype(np.float32).view(np.uint32)
    lsb = (u32 >> 16) & 1
    return ((u32 + 0x7FFF + lsb) >> 16).astype(np.uint16)


def bf16_to_f32(b: np.ndarray) -> np.ndarray:
    return (b.astype(np.uint32) << 16).view(np.float32)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/digits_mlp.npz")
    ap.add_argument("--out", default="/tmp/digits_bf16.ebfp16")
    args = ap.parse_args()

    d = np.load(args.spec)
    W1, b1 = d["W1"].astype(np.float32), d["b1"].astype(np.float32)  # (64, 32)
    W2, b2 = d["W2"].astype(np.float32), d["b2"].astype(np.float32)  # (32, 16)
    W3, b3 = d["W3"].astype(np.float32), d["b3"].astype(np.float32)  # (16, 10)
    X_te, y_te = d["X_te"].astype(np.float32), d["y_te"].astype(np.uint8)

    W1, W2, W3 = W1.T, W2.T, W3.T; bW1, bW2, bW3 = f32_to_bf16(W1), f32_to_bf16(W2), f32_to_bf16(W3)
    bX = f32_to_bf16(X_te)

    # Compute exact reference BF16 accuracy
    h1 = np.maximum(0.0, bf16_to_f32(bX) @ bf16_to_f32(bW1) + b1)
    bh1 = f32_to_bf16(h1)
    h2 = np.maximum(0.0, bf16_to_f32(bh1) @ bf16_to_f32(bW2) + b2)
    bh2 = f32_to_bf16(h2)
    out = bf16_to_f32(bh2) @ bf16_to_f32(bW3) + b3
    print(f"PyTorch-style BF16 ref acc: {100*(out.argmax(1)==y_te).mean():.2f}%")

    # Anchor exponents matching hardware: val = mag * 2^(e_anc - 20)
    e_anc0, e_anc1, e_anc2 = 127, 127, 127
    def enc_b(b, anc):
        return np.clip(np.rint(b * (2.0 ** (20 - anc))), -2**30, 2**30 - 1).astype(np.int32)

    K0, H1 = W1.shape
    H2 = W2.shape[1]
    biases = np.zeros(112, dtype=np.int32)
    biases[:H1] = enc_b(b1, e_anc0)
    biases[64:64+H2] = enc_b(b2, e_anc1)
    biases[96:106] = enc_b(b3, e_anc2)

    g0, g1 = H1 // 16, H2 // 16
    l2_base = g0 * K0
    l3_base = l2_base + g1 * H1
    total_slots = l3_base + H2

    slots = np.zeros((total_slots, 16), dtype=np.uint16)
    for g in range(g0):
        for k in range(K0):
            slots[g * K0 + k, :] = bW1[k, g * 16 : (g + 1) * 16]
    for g in range(g1):
        for k in range(H1):
            slots[l2_base + g * H1 + k, :] = bW2[k, g * 16 : (g + 1) * 16]
    for k in range(H2):
        slots[l3_base + k, :10] = bW3[k, :10]

    with open(args.out, "wb") as f:
        f.write(b"EBAZBF16")
        f.write(struct.pack("<12I",
            len(y_te), K0, H1, H2,
            g0, g1, l2_base, l3_base, total_slots,
            e_anc0, e_anc1, e_anc2,
        ))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(bX.tobytes())
        f.write(y_te.tobytes())
    print(f"Compiled {args.spec} -> {args.out} ({total_slots}/4096 slots, N={len(y_te)})")


if __name__ == "__main__":
    main()
