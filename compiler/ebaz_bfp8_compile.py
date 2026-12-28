#!/usr/bin/env python3
"""
Fast compiler for ebaz_hp01_bfp8_mlp (0xEBA200B0):
Packs any 3-layer BFP8 (exact 8-bit BF16 mantissa + shared exp) ReLU MLP up to:
  - K0 <= 784 (196 tiles of 4)
  - H1 <= 128 (16 groups of 8, 32 tiles of 4)
  - H2 <= 128 (16 groups of 8, 32 tiles of 4)
  - O  <= 10
  - Total weight lines <= 4096 (32 RAMB36E1 = 128 KiB = 131,072 params!)
"""
from __future__ import annotations
import argparse
import struct
import time
from pathlib import Path
import numpy as np

MAGIC = b"EBAZBF81"
LANES = 8
BLK = 4


def pad_to(n: int, m: int) -> int:
    return ((n + m - 1) // m) * m


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    t0 = time.perf_counter()
    d = np.load(args.spec)
    layers = [
        (d["qW1"], d["ib1"], int(d["sh1"])),
        (d["qW2"], d["ib2"], int(d["sh2"])),
        (d["qW3"], d["ib3"], 0),
    ]
    w_rows = []
    meta = []
    biases = []
    for qW, ib, sh in layers:
        K, N = qW.shape
        Kp, Np = pad_to(K, BLK), pad_to(N, LANES)
        Wp = np.zeros((Kp, Np), dtype=np.int8)
        Wp[:K, :N] = qW
        ibp = np.zeros(Np, dtype=np.int32)
        ibp[:N] = ib.astype(np.int32)
        kt_cnt, g_cnt = Kp // BLK, Np // LANES
        for grp in range(g_cnt):
            for kt in range(kt_cnt):
                row = []
                for lane in range(LANES):
                    seg = Wp[kt * BLK:(kt + 1) * BLK, grp * LANES + lane].view(np.uint8)
                    val = int(seg[0]) | (int(seg[1]) << 8) | (int(seg[2]) << 16) | (int(seg[3]) << 24)
                    row.append(val)
                w_rows.append(row)
        meta.append((kt_cnt, g_cnt, sh))
        biases.append(ibp)

    assert len(w_rows) <= 4096, f"Too many weight steps: {len(w_rows)} > 4096"
    qX = d["qX_te"]
    y = d["y_te"].astype(np.uint8)
    n_imgs = len(y)
    K0 = qX.shape[1]
    Kp0 = pad_to(K0, 8)  # 64-bit HP1 beat = 8 x int8 = 2 tiles of 4!
    Xp = np.zeros((n_imgs, Kp0), dtype=np.int8)
    Xp[:, :K0] = qX
    beats_per_img = Kp0 // 8
    k0_tiles = Kp0 // 4  # 2 tiles per beat!

    buf = bytearray()
    buf += MAGIC
    buf += struct.pack(
        "<10I",
        k0_tiles - 1, meta[1][0] - 1, meta[2][0] - 1,
        meta[0][1] - 1, meta[1][1] - 1,
        meta[0][2], meta[1][2],
        len(w_rows), n_imgs, beats_per_img,
    )
    buf += struct.pack("<3I", len(biases[0]), len(biases[1]), len(biases[2]))
    for row in w_rows:
        buf += struct.pack("<8I", *row)
    for b in biases:
        buf += b.astype(np.int32).tobytes()
    buf += Xp.view(np.uint8).tobytes()
    buf += y.tobytes()

    Path(args.out).write_bytes(buf)
    print(f"Compiled {args.spec} -> {args.out} ({len(buf):,} B, {len(w_rows)} steps, {n_imgs} imgs, {beats_per_img} beats/img) in {(time.perf_counter()-t0)*1000:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
