#!/usr/bin/env python3
"""Compile digits_mlp.npz -> EBAZFP32 binary for ebaz_hp01_fp32_mlp_dsp32 (0xEBA200C7)."""
import argparse
import struct
import numpy as np


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/digits_mlp.npz")
    ap.add_argument("--out", default="/tmp/digits_fp32.ebfp32")
    args = ap.parse_args()

    d = np.load(args.spec)
    W1, b1 = d["W1"].astype(np.float32), d["b1"].astype(np.float32)  # (64, 32)
    W2, b2 = d["W2"].astype(np.float32), d["b2"].astype(np.float32)  # (32, 16)
    W3, b3 = d["W3"].astype(np.float32), d["b3"].astype(np.float32)  # (16, 10)
    X_te, y_te = d["X_te"].astype(np.float32), d["y_te"].astype(np.uint8)

    h1 = np.maximum(0.0, X_te @ W1 + b1)
    h2 = np.maximum(0.0, h1 @ W2 + b2)
    out = h2 @ W3 + b3
    print(f"FP32 ref acc: {100*(out.argmax(1)==y_te).mean():.2f}%")

    e_anc0, e_anc1, e_anc2 = 127, 127, 127
    def enc_b(b, anc):
        return np.clip(np.rint(b * (2.0 ** (20 - anc))), -2**30, 2**30 - 1).astype(np.int32)

    biases = np.zeros(64, dtype=np.int32)
    biases[:32] = enc_b(b1, e_anc0)
    biases[32:48] = enc_b(b2, e_anc1)
    biases[48:58] = enc_b(b3, e_anc2)

    K0, H1 = W1.shape
    H2 = W2.shape[1]
    g0, g1 = H1 // 8, H2 // 8
    l2_base = g0 * K0
    l3_base = l2_base + g1 * H1
    total_slots = l3_base + 2 * H2  # 2 groups of 8 for 10 outputs

    slots = np.zeros((total_slots, 8), dtype=np.uint32)
    fW1, fW2, fW3 = W1.view(np.uint32), W2.view(np.uint32), W3.view(np.uint32)
    for g in range(g0):
        for k in range(K0):
            slots[g * K0 + k, :] = fW1[k, g * 8 : (g + 1) * 8]
    for g in range(g1):
        for k in range(H1):
            slots[l2_base + g * H1 + k, :] = fW2[k, g * 8 : (g + 1) * 8]
    for k in range(H2):
        slots[l3_base + k, :] = fW3[k, 0:8]
        slots[l3_base + H2 + k, :2] = fW3[k, 8:10]

    with open(args.out, "wb") as f:
        f.write(b"EBAZFP32")
        f.write(struct.pack("<12I",
            len(y_te), K0, H1, H2,
            g0, g1, l2_base, l3_base, total_slots,
            e_anc0, e_anc1, e_anc2,
        ))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(X_te.view(np.uint32).tobytes())
        f.write(y_te.tobytes())
    print(f"Compiled {args.spec} -> {args.out} ({total_slots}/512 slots, N={len(y_te)})")


if __name__ == "__main__":
    main()
