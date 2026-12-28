#!/usr/bin/env python3
"""Compile a BFP8 MLP .npz spec into EBAZBF86 binary for ebaz_hp01_bfp8_dsp32_z1_2e2o (0xEBA200C1)."""
import argparse
import struct
import time
import numpy as np


def enc_sm8(v: int) -> int:
    if v < 0:
        return 0x80 | min(127, -int(v))
    return min(127, int(v))


def pack_eo_pair(w_e: int, w_o: int) -> int:
    return (enc_sm8(w_o) << 8) | enc_sm8(w_e)


def compile_model(spec_path: str, out_path: str) -> None:
    t0 = time.perf_counter()
    d = np.load(spec_path)
    qW1 = d["qW1"].astype(np.int32)  # (K0, H1)
    qW2 = d["qW2"].astype(np.int32)  # (H1, H2)
    qW3 = d["qW3"].astype(np.int32)  # (H2, 10)
    ib1 = d["ib1"].astype(np.int32)
    ib2 = d["ib2"].astype(np.int32)
    ib3 = d["ib3"].astype(np.int32)
    sh1 = int(d["sh1"])
    sh2 = int(d["sh2"])
    qX = d["qX_te"].astype(np.int8)   # (N, K0)
    y_te = d["y_te"].astype(np.uint8)

    K0, H1 = qW1.shape
    H2 = qW2.shape[1]
    assert K0 % 8 == 0 and H1 % 16 == 0 and H2 % 16 == 0 and H1 <= 128 and H2 <= 128
    assert qW3.shape[1] == 10

    g0 = H1 // 16
    g1 = H2 // 16
    k0h = K0 // 2
    k1h = H1 // 2
    k2h = H2 // 2
    l2_base = g0 * k0h
    l3_base = l2_base + g1 * k1h
    total_slots = l3_base + k2h
    assert total_slots <= 4096, f"total_slots={total_slots} > 4096!"

    # Build weights: (total_slots, 16) uint32 with {16'd0, w_odd_sm8, w_even_sm8}
    slots = np.zeros((total_slots, 16), dtype=np.uint32)
    for g in range(g0):
        base = g * k0h
        for kh in range(k0h):
            ke, ko = 2 * kh, 2 * kh + 1
            for l in range(16):
                slots[base + kh, l] = pack_eo_pair(qW1[ke, g * 16 + l], qW1[ko, g * 16 + l])
    for g in range(g1):
        base = l2_base + g * k1h
        for kh in range(k1h):
            ke, ko = 2 * kh, 2 * kh + 1
            for l in range(16):
                slots[base + kh, l] = pack_eo_pair(qW2[ke, g * 16 + l], qW2[ko, g * 16 + l])
    for kh in range(k2h):
        ke, ko = 2 * kh, 2 * kh + 1
        for l in range(10):
            slots[l3_base + kh, l] = pack_eo_pair(qW3[ke, l], qW3[ko, l])

    # Biases: 128 + 128 + 16 int32
    biases = np.zeros(272, dtype=np.int32)
    biases[:H1] = ib1
    biases[128:128 + H2] = ib2
    biases[256:266] = ib3

    # Test inputs: sign-magnitude 8-bit
    N = qX.shape[0]
    X_sm = np.zeros((N, K0), dtype=np.uint8)
    neg = qX < 0
    X_sm[neg] = 0x80 | np.minimum(127, (-qX[neg].astype(np.int32))).astype(np.uint8)
    X_sm[~neg] = np.minimum(127, qX[~neg].astype(np.int32)).astype(np.uint8)

    with open(out_path, "wb") as f:
        f.write(b"EBAZBF86")
        f.write(struct.pack("<12I",
            N, K0, H1, H2,
            g0, g1, k0h, k1h, k2h,
            l2_base, l3_base, total_slots
        ))
        f.write(struct.pack("<2I", sh1, sh2))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(X_sm.tobytes())
        f.write(y_te.tobytes())

    ms = (time.perf_counter() - t0) * 1e3
    print(f"Compiled {spec_path} -> {out_path} ({total_slots}/4096 slots, l2={l2_base}, l3={l3_base}) in {ms:.2f} ms")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    compile_model(args.spec, args.out)
