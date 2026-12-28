#!/usr/bin/env python3
"""
Sub-second (<0.05s) compiler for the reusable `ebaz_hp01_mxfp4_mlp_bram` (0xEBA20052)
overlay! Zero `yosys` and zero `nextpnr-xilinx` re-runs for any new model / weights /
layer shape up to 64 -> 64 -> 64 -> 10!

Usage:
  time python3 compiler/ebaz_fast_compile.py --spec artifacts/ml_models/auto_mlp/auto_mlp.npz --out /tmp/digits.ebaz
  time python3 compiler/ebaz_fast_compile.py --spec artifacts/ml_models/digits_wide/digits_wide.npz --out /tmp/digits_wide.ebaz
"""
from __future__ import annotations

import argparse
import struct
import time
from pathlib import Path
import numpy as np

MAGIC = b"EBAZMLP1"
LANES = 8
BLK = 16


def pad_to(n: int, m: int) -> int:
    return ((n + m - 1) // m) * m


def pack64(c16: np.ndarray) -> int:
    v = 0
    for k in range(BLK):
        v |= (int(c16[k]) & 0xF) << (4 * k)
    return v


def compile_payload(spec_path: Path, out_path: Path) -> dict:
    t0 = time.perf_counter()
    d = np.load(spec_path)
    layers = [
        (d["cW1"], d["ib1"], int(d["sh1"])),
        (d["cW2"], d["ib2"], int(d["sh2"])),
        (d["cW3"], d["ib3"], 0),
    ]
    w_rows: list[list[int]] = []
    meta = []
    biases = []
    for li, (cW, ib, sh) in enumerate(layers):
        K, N = cW.shape
        Kp, Np = pad_to(K, BLK), pad_to(N, LANES)
        cWp = np.zeros((Kp, Np), dtype=np.uint8)
        cWp[:K, :N] = cW
        ibp = np.zeros(Np, dtype=np.int16)
        ibp[:N] = ib.astype(np.int16)
        kt_cnt, g_cnt = Kp // BLK, Np // LANES
        for grp in range(g_cnt):
            for kt in range(kt_cnt):
                w8 = [pack64(cWp[kt * BLK:(kt + 1) * BLK, grp * LANES + lane]) for lane in range(LANES)]
                w_rows.append(w8)
        meta.append((kt_cnt, g_cnt, sh))
        biases.append(ibp)

    cX = d["cX_te"]
    y = d["y_te"].astype(np.uint8)
    n_imgs = len(y)
    k0_tiles = meta[0][0]
    Kp0 = pad_to(cX.shape[1], BLK)
    cXp = np.zeros((n_imgs, Kp0), dtype=np.uint8)
    cXp[:, :cX.shape[1]] = cX

    buf = bytearray()
    # Header (40 bytes)
    buf += MAGIC
    buf += struct.pack(
        "<8I",
        k0_tiles - 1, meta[1][0] - 1, meta[2][0] - 1,
        meta[0][1] - 1, meta[1][1] - 1,
        meta[0][2], meta[1][2],
        len(w_rows),
    )
    buf += struct.pack("<3I", len(biases[0]), len(biases[1]), len(biases[2]))
    buf += struct.pack("<2I", n_imgs, k0_tiles)
    # Weights: n_steps * 8 * uint64
    for w8 in w_rows:
        buf += struct.pack("<8Q", *w8)
    # Biases: int16 arrays
    for b in biases:
        buf += b.tobytes()
    # Test inputs: n_imgs * k0_tiles * uint64 + labels
    for i in range(n_imgs):
        q = [pack64(cXp[i, kt * BLK:(kt + 1) * BLK]) for kt in range(k0_tiles)]
        buf += struct.pack(f"<{k0_tiles}Q", *q)
    buf += y.tobytes()

    out_path.write_bytes(buf)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "out": str(out_path),
        "bytes": len(buf),
        "w_steps": len(w_rows),
        "n_imgs": n_imgs,
        "compile_ms": round(dt_ms, 2),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    info = compile_payload(Path(args.spec), Path(args.out))
    print(f"Compiled {args.spec} -> {info['out']} ({info['bytes']} B, {info['w_steps']} steps) in {info['compile_ms']:.2f} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
