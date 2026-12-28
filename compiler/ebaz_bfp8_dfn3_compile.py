#!/usr/bin/env python3
"""Compile bfp8_dfn3_erb_gru.npz -> EBAZDFN3 binary for ebaz_hp01_bfp8_dfn3_dsp32 (0xEBA200C4)."""
import argparse
import struct
import numpy as np


def enc_sm8(v: int) -> int:
    if v < 0:
        return 0x80 | min(127, -int(v))
    return min(127, int(v))


def pack4(a: int, b: int, c: int, d: int) -> int:
    return enc_sm8(a) | (enc_sm8(b) << 8) | (enc_sm8(c) << 16) | (enc_sm8(d) << 24)


def pack_mat(W: np.ndarray, base: int, slots: np.ndarray) -> None:
    O, K = W.shape
    ng = O // 16
    nt = K // 4
    for g in range(ng):
        for kt in range(nt):
            s = base + g * nt + kt
            for l in range(16):
                r = g * 16 + l
                slots[s, l] = pack4(W[r, kt*4], W[r, kt*4+1], W[r, kt*4+2], W[r, kt*4+3])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/bfp8_dfn3_erb_gru.npz")
    ap.add_argument("--out", default="/tmp/bfp8_dfn3.ebfp8dfn3")
    args = ap.parse_args()

    d = np.load(args.spec)
    slots = np.zeros((128, 16), dtype=np.uint32)
    pack_mat(d["qW_enc"].astype(np.int32), 0, slots)
    pack_mat(d["qW_rz"].astype(np.int32), 16, slots)
    pack_mat(d["qW_ni"].astype(np.int32), 80, slots)
    pack_mat(d["qW_nh"].astype(np.int32), 96, slots)
    pack_mat(d["qW_g"].astype(np.int32), 112, slots)

    biases = np.concatenate([
        d["ib_enc"], d["ib_rz"], d["ib_ni"], d["ib_nh"], d["ib_g"]
    ]).astype(np.int32)
    assert len(biases) == 192

    sig_lut = d["sig_lut"].astype(np.uint8)
    tanh_lut = d["tanh_lut"].astype(np.uint8)
    luts = np.array([int(sig_lut[i]) | (int(tanh_lut[i]) << 8) for i in range(256)], dtype=np.uint32)

    qX = d["qX_te"].astype(np.uint8)  # (N, 32, 32)
    C_te = d["C_te"].astype(np.float32)
    X_te = d["X_te"].astype(np.float32)
    N = min(32, qX.shape[0])
    sh = [int(d["sh_enc"]), int(d["sh_rz"]), int(d["sh_n"]), int(d["sh_g"])]

    with open(args.out, "wb") as f:
        f.write(b"EBAZDFN3")
        f.write(struct.pack("<5I", N, *sh))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(luts.tobytes())
        f.write(qX[:N].tobytes())
        f.write(X_te[:N].tobytes())
        f.write(C_te[:N].tobytes())
    print(f"Compiled {args.spec} -> {args.out} (128/128 slots, N={N}, sh={tuple(sh)})")


if __name__ == "__main__":
    main()
