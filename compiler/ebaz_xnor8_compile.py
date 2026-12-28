#!/usr/bin/env python3
"""
Fast compiler for ebaz_hp01_xnor_mnist_8l (0xEBA20072):
8 output lanes x 64-bit XNOR-popcount x 2 images = 2,048 OP/cyc (0 DSP, 16 RAMB18E1)!
  - L1 (784->128): 16 groups (8 neurons/grp) x 13 tiles (64b/tile, +48 zero pad) = 208 steps
  - L2 (128->64):   8 groups (8 neurons/grp) x  2 tiles                           =  16 steps
  - L3 ( 64->10):   2 groups (8+2+6 pad)     x  1 tile                            =   2 steps
  Total = 226 steps x 64 B = 14,464 B (fits in 256-deep BRAM!).
"""
from __future__ import annotations
import struct
import time
from pathlib import Path
import numpy as np

MAGIC = b"EBAZXNR8"


def pack_u64(bits64: np.ndarray) -> int:
    v = 0
    for i in range(len(bits64)):
        if bits64[i]:
            v |= (1 << i)
    return v


def main() -> int:
    t0 = time.perf_counter()
    root = Path(__file__).resolve().parent.parent
    d = np.load(root / "artifacts/ml_models/mnist_xnor/mnist_xnor.npz")
    W1, W2, W3 = d["W1"], d["W2"], d["W3"]
    PAD1 = 832 - 784
    pt1 = (d["pt1"].astype(np.int16) + PAD1).astype(np.int16)
    pt2 = d["pt2"].astype(np.int16)
    b3 = d["b3"].astype(np.int16)
    X_te, y_te = d["X_te"], d["y_te"].astype(np.uint8)

    W1p = np.zeros((128, 832), dtype=np.uint8)
    W1p[:, :784] = W1
    W3p = np.zeros((16, 64), dtype=np.uint8)
    W3p[:10, :] = W3
    b3p = np.zeros(16, dtype=np.int16)
    b3p[:10] = b3

    w_rows = []
    for g in range(16):
        for kt in range(13):
            w_rows.append([pack_u64(W1p[g * 8 + lane, kt * 64:(kt + 1) * 64]) for lane in range(8)])
    for g in range(8):
        for kt in range(2):
            w_rows.append([pack_u64(W2[g * 8 + lane, kt * 64:(kt + 1) * 64]) for lane in range(8)])
    for g in range(2):
        w_rows.append([pack_u64(W3p[g * 8 + lane, :]) for lane in range(8)])
    assert len(w_rows) == 226

    n_imgs = len(y_te)
    Xp = np.zeros((n_imgs, 832), dtype=np.uint8)
    Xp[:, :784] = X_te

    buf = bytearray()
    buf += MAGIC
    buf += struct.pack("<4I", len(w_rows), n_imgs, 13, 0)
    for row in w_rows:
        buf += struct.pack("<8Q", *row)
    buf += pt1.tobytes()
    buf += pt2.tobytes()
    buf += b3p.tobytes()
    for i in range(n_imgs):
        words = [pack_u64(Xp[i, kt * 64:(kt + 1) * 64]) for kt in range(13)]
        buf += struct.pack("<13Q", *words)
    buf += y_te.tobytes()

    out = Path("/tmp/mnist_xnor8.exnor")
    out.write_bytes(buf)
    print(f"Compiled {out} ({len(buf):,} B, {len(w_rows)} steps, {n_imgs} imgs) in {(time.perf_counter()-t0)*1000:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
