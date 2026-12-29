#!/usr/bin/env python3
"""Compile bfp8_tiny_vit_ffn_exact.npz -> EBAZVFFN binary for 0xEBA200CE."""
import argparse
import struct
import numpy as np


def enc_sm8(v: int) -> int:
    v = int(v)
    return (0x80 | min(127, -v)) if v < 0 else min(127, v)


def pack4_sm(a: int, b: int, c: int, d: int) -> int:
    return enc_sm8(a) | (enc_sm8(b) << 8) | (enc_sm8(c) << 16) | (enc_sm8(d) << 24)


def pack4_tc(a: int, b: int, c: int, d: int) -> int:
    return (int(a) & 0xFF) | ((int(b) & 0xFF) << 8) | ((int(c) & 0xFF) << 16) | ((int(d) & 0xFF) << 24)


def pack_mat(W: np.ndarray, base: int, slots: np.ndarray) -> None:
    O, K = W.shape
    for g in range(O // 16):
        for kt in range(K // 4):
            s = base + g * (K // 4) + kt
            for l in range(16):
                r = g * 16 + l
                slots[s, l] = pack4_sm(W[r, kt * 4], W[r, kt * 4 + 1], W[r, kt * 4 + 2], W[r, kt * 4 + 3])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", default="artifacts/ml_models/bfp8_tiny_vit_ffn_exact.npz")
    ap.add_argument("--out", default="/tmp/bfp8_tiny_vit_ffn.ebfp8vffn")
    args = ap.parse_args()

    d = np.load(args.spec)
    slots = np.zeros((136, 16), dtype=np.uint32)
    pack_mat(d["qWq"].astype(np.int32), 0, slots)
    pack_mat(d["qWk"].astype(np.int32), 16, slots)
    pack_mat(d["qWv"].astype(np.int32), 32, slots)
    pack_mat(d["qWo"].astype(np.int32), 48, slots)
    W_cls = np.zeros((16, 32), dtype=np.int32)
    W_cls[:10] = d["qWc"].astype(np.int32)
    pack_mat(W_cls, 64, slots)
    pack_mat(d["qF1"].astype(np.int32), 72, slots)
    pack_mat(d["qF2"].astype(np.int32), 104, slots)

    pos_flat = d["qPos"].astype(np.int8).reshape(-1)
    pos_words = np.array(
        [pack4_tc(pos_flat[i], pos_flat[i + 1], pos_flat[i + 2], pos_flat[i + 3]) for i in range(0, 512, 4)],
        dtype=np.uint32,
    )
    ibc = d["ibc"].astype(np.int32)
    exp_lut = d["exp_lut"].astype(np.uint8)
    qX = d["qX_te"].astype(np.uint8)
    y = d["y_te"].astype(np.uint8)
    N = int(qX.shape[0])

    sh = [
        int(d["sh_q"]), int(d["sh_k"]), int(d["sh_v"]), int(d["sh_s"]),
        int(d["sh_o"]), int(d["sh_res1"]), int(d["sh_f1"]), int(d["sh_f2"]), int(d["sh_res2"]),
    ]
    with open(args.out, "wb") as f:
        f.write(b"EBAZVFFN")
        f.write(struct.pack("<10I", N, *sh))
        f.write(slots.tobytes())
        f.write(pos_words.tobytes())
        f.write(ibc.tobytes())
        f.write(exp_lut.tobytes())
        f.write(qX.tobytes())
        f.write(y.tobytes())
    print(f"Compiled {args.spec} -> {args.out} (136/256 slots, N={N}, sh={tuple(sh)})")


if __name__ == "__main__":
    main()
