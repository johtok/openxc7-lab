#!/usr/bin/env python3
"""
Golomb-Rice Entropy Coding for Sparse/Laplacian Quantized QNN Weights.
Compresses 2,000 signed INT8 weights losslessly inside RAMB36E1, reporting
exact bits/weight and BRAM savings vs raw 8-bit storage!
"""
from __future__ import annotations
import numpy as np


def zigzag_encode(x: int) -> int:
    return (x << 1) if x >= 0 else ((-x) << 1) - 1


def zigzag_decode(z: int) -> int:
    return (z >> 1) if (z & 1) == 0 else -((z + 1) >> 1)


def gr_encode(vals: np.ndarray, k: int) -> list[int]:
    bits: list[int] = []
    mask = (1 << k) - 1
    for v in vals:
        z = zigzag_encode(int(v))
        q = z >> k
        r = z & mask
        bits.extend([1] * q)
        bits.append(0)
        for i in range(k - 1, -1, -1):
            bits.append((r >> i) & 1)
    return bits


def gr_decode(bits: list[int], k: int, count: int) -> np.ndarray:
    out = []
    idx = 0
    for _ in range(count):
        q = 0
        while bits[idx] == 1:
            q += 1
            idx += 1
        idx += 1
        r = 0
        for _ in range(k):
            r = (r << 1) | bits[idx]
            idx += 1
        out.append(zigzag_decode((q << k) | r))
    return np.array(out, dtype=np.int16)


def main() -> None:
    rng = np.random.default_rng(64)
    # Realistic Laplacian-distributed pruned/quantized neural weights
    w = np.clip(np.round(rng.laplace(0.0, 1.8, size=2000)), -128, 127).astype(np.int16)
    raw_bits = len(w) * 8
    best = min(((len(gr_encode(w, k)), k) for k in range(1, 6)), key=lambda t: t[0])
    n_bits, best_k = best
    encoded = gr_encode(w, best_k)
    decoded = gr_decode(encoded, best_k, len(w))
    assert np.array_equal(w, decoded), "Golomb-Rice round-trip mismatch!"
    bpw = n_bits / len(w)
    print(f"=== Golomb-Rice Lossless Weight Compression (2,000 INT8 QNN weights) ===")
    print(f"  Raw INT8       : {raw_bits:6d} bits (8.00 bits/weight)")
    print(f"  Golomb-Rice k={best_k}: {n_bits:6d} bits ({bpw:.2f} bits/weight, -{(1 - n_bits/raw_bits)*100:.1f}% BRAM, EXACT!)")


if __name__ == "__main__":
    main()
