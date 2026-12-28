#!/usr/bin/env python3
"""
Fast compiler for ebaz_hp01_xnor_mnist (0xEBA20070):
Packs 1-bit MNIST 784->128->64->10 weights (13.3 KiB), thresholds, biases, and 1,000 test images
into /tmp/mnist_xnor.exnor for 16-lane x 64-bit x 4-image (8,192 OP/cyc!) XNOR-popcount execution.

Weight layout (16 lanes x 64-bit per step):
  - L1 (784->128): 8 groups (16 neurons/grp) x 13 tiles (64 bits/tile, padded 784->832) = 104 steps
  - L2 (128->64):  4 groups (16 neurons/grp) x  2 tiles (64 bits/tile)                  =   8 steps
  - L3 ( 64->10):  1 group  (10 neurons+6 pad) x 1 tile (64 bits/tile)                  =   1 step
  Total = 113 steps x 128 B = 14,464 B (fits in 256-deep BRAM with 2.26x room to spare!)
  NOTE: padded bits in L1 tile 12 (bits 16..63) are handled by setting x=0 AND w=0 in unused bits?
  Wait: XNOR(0,0)=1 adds +48 to EVERY neuron's popcount! So we simply add +48 to pt1[j] (exact!).
"""
from __future__ import annotations
import struct
import time
from pathlib import Path
import numpy as np

MAGIC = b"EBAZXNR1"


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
    W1 = d["W1"]  # (128, 784) uint8 {0,1}
    W2 = d["W2"]  # (64, 128)
    W3 = d["W3"]  # (10, 64)
    # Pad L1 from 784 -> 832 (+48 zero bits). XNOR(0,0)=1 adds +48 to every L1 popcount!
    PAD1 = 832 - 784  # 48
    pt1 = (d["pt1"].astype(np.int16) + PAD1).astype(np.int16)
    pt2 = d["pt2"].astype(np.int16)
    b3 = d["b3"].astype(np.int16)
    X_te = d["X_te"]  # (1000, 784)
    y_te = d["y_te"].astype(np.uint8)

    W1p = np.zeros((128, 832), dtype=np.uint8)
    W1p[:, :784] = W1
    W3p = np.zeros((16, 64), dtype=np.uint8)
    W3p[:10, :] = W3
    b3p = np.zeros(16, dtype=np.int16)
    b3p[:10] = b3

    w_rows = []
    # L1: 8 groups x 13 tiles = 104 steps
    for g in range(8):
        for kt in range(13):
            w_rows.append([pack_u64(W1p[g * 16 + lane, kt * 64:(kt + 1) * 64]) for lane in range(16)])
    # L2: 4 groups x 2 tiles = 8 steps
    for g in range(4):
        for kt in range(2):
            w_rows.append([pack_u64(W2[g * 16 + lane, kt * 64:(kt + 1) * 64]) for lane in range(16)])
    # L3: 1 group x 1 tile = 1 step
    w_rows.append([pack_u64(W3p[lane, :]) for lane in range(16)])
    assert len(w_rows) == 113

    n_imgs = len(y_te)
    Xp = np.zeros((n_imgs, 832), dtype=np.uint8)
    Xp[:, :784] = X_te

    # Verify exact padded XNOR-popcount match!
    x_i = Xp.astype(np.int32)
    w1_i = W1p.astype(np.int32)
    pc1 = (x_i @ w1_i.T) + ((1 - x_i) @ (1 - w1_i).T)
    h1 = (pc1 >= pt1[None, :]).astype(np.int32)
    w2_i = W2.astype(np.int32)
    pc2 = (h1 @ w2_i.T) + ((1 - h1) @ (1 - w2_i).T)
    h2 = (pc2 >= pt2[None, :]).astype(np.int32)
    w3_i = W3.astype(np.int32)
    pc3 = (h2 @ w3_i.T) + ((1 - h2) @ (1 - w3_i).T) + d["b3"][None, :]
    acc_chk = (np.argmax(pc3, axis=1) == y_te).mean()

    buf = bytearray()
    buf += MAGIC
    buf += struct.pack("<4I", len(w_rows), n_imgs, 13, 0)
    for row in w_rows:
        buf += struct.pack("<16Q", *row)
    buf += pt1.tobytes()
    buf += pt2.tobytes()
    buf += b3p.tobytes()
    for i in range(n_imgs):
        words = [pack_u64(Xp[i, kt * 64:(kt + 1) * 64]) for kt in range(13)]
        buf += struct.pack("<13Q", *words)
    buf += y_te.tobytes()

    out = Path("/tmp/mnist_xnor.exnor")
    out.write_bytes(buf)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    print(f"Compiled {out} ({len(buf):,} B, {len(w_rows)} steps, {n_imgs} imgs) in {dt_ms:.2f} ms | chk_acc={acc_chk*100:.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
