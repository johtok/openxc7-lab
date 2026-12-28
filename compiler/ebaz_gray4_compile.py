#!/usr/bin/env python3
"""
Fast compiler for ebaz_hp01_gray4_mnist (0xEBA20080):
4-bit GRAYSCALE MNIST 784->128->64->10 (96.58% on 10k test, ZERO DSP48E1!).
Layout:
  - W1/W2 (1-bit, 8 lanes x 64b): L1=16*13=208 steps, L2=8*2=16 steps -> 224 steps (14,336 B)
  - it1 (128 x int16), pt2 (64 x int16), b3 (10 x int16)
  - W3_i8 (10 classes x 64 int8 = 640 B, packed as 80 x uint64!)
  - X_q4 (1000 imgs x 13 tiles x 4 bit-planes = 52 x uint64 per image)
"""
from __future__ import annotations
import struct
import time
from pathlib import Path
import numpy as np

MAGIC = b"EBAZGR41"


def pack_u64(bits64: np.ndarray) -> int:
    v = 0
    for i in range(len(bits64)):
        if bits64[i]:
            v |= (1 << i)
    return v


def main() -> int:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent.parent
    d = np.load(root / "artifacts/ml_models/mnist_gray4/mnist_gray4.npz")
    W1 = d["W1"]          # (128, 784) uint8 {0,1}
    W2 = d["W2"]          # (64, 128) uint8 {0,1}
    W3_i8 = d["W3_i8"]    # (10, 64) int8
    it1 = d["it1"].astype(np.int16)
    pt2 = d["pt2"].astype(np.int16)
    b3 = d["b3_i16"].astype(np.int16)
    X_q4 = d["X_q4"]      # (1000, 784) uint8 {0..15}
    y_te = d["y_te"].astype(np.uint8)

    W1p = np.zeros((128, 832), dtype=np.uint8)
    W1p[:, :784] = W1
    w_rows = []
    for g in range(16):
        for kt in range(13):
            w_rows.append([pack_u64(W1p[g * 8 + lane, kt * 64:(kt + 1) * 64]) for lane in range(8)])
    for g in range(8):
        for kt in range(2):
            w_rows.append([pack_u64(W2[g * 8 + lane, kt * 64:(kt + 1) * 64]) for lane in range(8)])
    assert len(w_rows) == 224

    # Pack W3_i8 (10 x 64 int8) as 80 uint64 (8 bytes/beat, 8 beats per class)
    w3_bytes = W3_i8.astype(np.int8).tobytes()
    assert len(w3_bytes) == 640

    # Pack X_q4 as 4 bit-planes x 13 tiles per image (order: tile0..12 for b0, b1, b2, b3?
    # Easier for HW streaming: for tile in 0..12: b0, b1, b2, b3 -> 52 x uint64 per image!)
    n_imgs = len(y_te)
    Xp = np.zeros((n_imgs, 832), dtype=np.uint8)
    Xp[:, :784] = X_q4
    x_words = np.zeros((n_imgs, 52), dtype=np.uint64)
    for i in range(n_imgs):
        for kt in range(13):
            seg = Xp[i, kt * 64:(kt + 1) * 64]
            for b in range(4):
                x_words[i, kt * 4 + b] = pack_u64((seg >> b) & 1)

    buf = bytearray()
    buf += MAGIC
    buf += struct.pack("<4I", len(w_rows), n_imgs, 52, 80)
    for row in w_rows:
        buf += struct.pack("<8Q", *row)
    buf += w3_bytes
    buf += it1.tobytes()
    buf += pt2.tobytes()
    buf += b3.tobytes()
    buf += x_words.tobytes()
    buf += y_te.tobytes()

    out = Path("/tmp/mnist_gray4.egr4")
    out.write_bytes(buf)
    print(f"Compiled {out} ({len(buf):,} B, {len(w_rows)} steps, {n_imgs} imgs) in {(time.perf_counter()-t0)*1000:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
