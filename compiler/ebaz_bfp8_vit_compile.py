#!/usr/bin/env python3
"""Compile bfp8_tiny_vit_exact.npz -> EBAZVIT1 binary for ebaz_hp01_bfp8_vit_dsp32 (0xEBA200CD)."""
import argparse
import struct
import numpy as np


def enc_sm8(v: int) -> int:
    v = int(v)
    if v < 0:
        return 0x80 | min(127, -v)
    return min(127, v)


def pack4_sm(a: int, b: int, c: int, d: int) -> int:
    return enc_sm8(a) | (enc_sm8(b) << 8) | (enc_sm8(c) << 16) | (enc_sm8(d) << 24)


def pack4_tc(a: int, b: int, c: int, d: int) -> int:
    return (int(a) & 0xFF) | ((int(b) & 0xFF) << 8) | ((int(c) & 0xFF) << 16) | ((int(d) & 0xFF) << 24)


def pack_mat(W: np.ndarray, base: int, slots: np.ndarray) -> None:
    O, K = W.shape
    ng = O // 16
    nt = K // 4
    for g in range(ng):
        for kt in range(nt):
            s = base + g * nt + kt
            for l in range(16):
                r = g * 16 + l
                slots[s, l] = pack4_sm(W[r, kt * 4], W[r, kt * 4 + 1], W[r, kt * 4 + 2], W[r, kt * 4 + 3])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/bfp8_tiny_vit_exact.npz")
    ap.add_argument("--out", default="/tmp/bfp8_tiny_vit.ebfp8vit")
    args = ap.parse_args()

    d = np.load(args.spec)
    slots = np.zeros((72, 16), dtype=np.uint32)
    pack_mat(d["qWq"].astype(np.int32), 0, slots)
    pack_mat(d["qWk"].astype(np.int32), 16, slots)
    pack_mat(d["qWv"].astype(np.int32), 32, slots)
    pack_mat(d["qWo"].astype(np.int32), 48, slots)
    W_cls = np.zeros((16, 32), dtype=np.int32)
    W_cls[:10] = d["qWc"].astype(np.int32)
    pack_mat(W_cls, 64, slots)

    pos_flat = d["qPos"].astype(np.int8).reshape(-1)
    assert len(pos_flat) == 512
    pos_words = np.array(
        [pack4_tc(pos_flat[i], pos_flat[i + 1], pos_flat[i + 2], pos_flat[i + 3]) for i in range(0, 512, 4)],
        dtype=np.uint32,
    )

    ibc = d["ibc"].astype(np.int32)
    assert len(ibc) == 10
    exp_lut = d["exp_lut"].astype(np.uint8)
    assert len(exp_lut) == 256

    qX = d["qX_te"].astype(np.uint8)  # (N, 16, 32)
    y = d["y_te"].astype(np.uint8)
    N = int(qX.shape[0])

    sh = [int(d["sh_q"]), int(d["sh_k"]), int(d["sh_v"]), int(d["sh_s"]), int(d["sh_o"]), int(d["sh_res"])]

    with open(args.out, "wb") as f:
        f.write(b"EBAZVIT1")
        f.write(struct.pack("<7I", N, *sh))
        f.write(slots.tobytes())
        f.write(pos_words.tobytes())
        f.write(ibc.tobytes())
        f.write(exp_lut.tobytes())
        f.write(qX.tobytes())
        f.write(y.tobytes())
    print(f"Compiled {args.spec} -> {args.out} (72/128 slots, N={N}, sh={tuple(sh)})")


if __name__ == "__main__":
    main()
