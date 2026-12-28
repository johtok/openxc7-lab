#!/usr/bin/env python3
"""Compile bfp8_lstm_mnist.npz -> EBAZLST1 binary for ebaz_hp01_bfp8_lstm_dsp32 (0xEBA200C3)."""
import argparse
import struct
import numpy as np


def enc_sm8(v: int) -> int:
    if v < 0:
        return 0x80 | min(127, -int(v))
    return min(127, int(v))


def pack4(a: int, b: int, c: int, d: int) -> int:
    return enc_sm8(a) | (enc_sm8(b) << 8) | (enc_sm8(c) << 16) | (enc_sm8(d) << 24)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/bfp8_lstm_mnist.npz")
    ap.add_argument("--out", default="/tmp/bfp8_lstm_mnist.ebfp8lstm")
    args = ap.parse_args()

    d = np.load(args.spec)
    qWg = d["qWg"].astype(np.int32)  # (128, 60)
    ibg = d["ibg"].astype(np.int32)  # (128,)
    sh_g = int(d["sh_g"])
    qWc = d["qWc"].astype(np.int32)  # (10, 32)
    ibc = d["ibc"].astype(np.int32)  # (10,)
    sig_lut = d["sig_lut"].astype(np.uint8)
    tanh_lut = d["tanh_lut"].astype(np.uint8)
    tanhc_lut = d["tanhc_lut"].astype(np.uint8)
    qX = d["qX_te"].astype(np.uint8).reshape(-1, 784)
    y = d["y_te"].astype(np.uint8)
    N = qX.shape[0]

    slots = np.zeros((128, 16), dtype=np.uint32)
    # Slots 0..119: 8 groups x 15 kt (u = [x_t(28), h_{t-1}(32)])
    for g in range(8):
        for kt in range(15):
            s = g * 15 + kt
            for l in range(16):
                row = g * 16 + l
                ws = [qWg[row, kt*4 + i] for i in range(4)]
                slots[s, l] = pack4(*ws)
    # Slots 120..127: FC(32->10)
    for kt in range(8):
        for cls in range(10):
            ws = [qWc[cls, kt*4 + i] for i in range(4)]
            slots[120 + kt, cls] = pack4(*ws)

    biases = np.zeros(138, dtype=np.int32)
    biases[:128] = ibg
    biases[128:138] = ibc

    luts = np.zeros(256, dtype=np.uint32)
    for i in range(256):
        luts[i] = int(sig_lut[i]) | (int(tanh_lut[i]) << 8) | (int(tanhc_lut[i]) << 16)

    with open(args.out, "wb") as f:
        f.write(b"EBAZLST1")
        f.write(struct.pack("<2I", N, sh_g))
        f.write(slots.tobytes())
        f.write(biases.tobytes())
        f.write(luts.tobytes())
        f.write(qX.tobytes())
        f.write(y.tobytes())
    print(f"Compiled {args.spec} -> {args.out} (128/128 slots, N={N}, sh_g={sh_g})")


if __name__ == "__main__":
    main()
