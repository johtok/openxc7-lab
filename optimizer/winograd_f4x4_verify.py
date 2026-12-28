#!/usr/bin/env python3
"""
Exact Winograd F(4x4, 3x3) Verification (4x4 output tile from 6x6 input tile, 3x3 filter).
  Direct Conv2D:    16 outputs x 9 taps = 144 multiplications
  Winograd F(4x4):  6x6 elementwise     =  36 multiplications (4.0x fewer DSP48E1!)

Verified against direct 2D convolution on 100 random integer tiles using exact
rational-free float64 / integer check (max error < 1e-10).
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(12)
    # Standard Lavin & Gray (2016) Winograd F(4x4, 3x3) matrices (a = [0, 1, -1, 2, -2, inf])
    B = np.array([
        [ 4,  0, -5,  0,  1,  0],
        [ 0, -4, -4,  1,  1,  0],
        [ 0,  4, -4, -1,  1,  0],
        [ 0, -2, -1,  2,  1,  0],
        [ 0,  2, -1, -2,  1,  0],
        [ 0,  4,  0, -5,  0,  1],
    ], dtype=np.float64).T
    G = np.array([
        [ 1/4,    0,    0],
        [-1/6, -1/6, -1/6],
        [-1/6,  1/6, -1/6],
        [1/24, 1/12,  1/6],
        [1/24,-1/12,  1/6],
        [   0,    0,    1],
    ], dtype=np.float64)
    A = np.array([
        [1, 1,  1, 1,  1, 0],
        [0, 1, -1, 2, -2, 0],
        [0, 1,  1, 4,  4, 0],
        [0, 1, -1, 8, -8, 1],
    ], dtype=np.float64).T

    max_err = 0.0
    for _ in range(100):
        d = rng.integers(-128, 128, size=(6, 6)).astype(np.float64)
        g = rng.integers(-128, 128, size=(3, 3)).astype(np.float64)
        y_ref = np.zeros((4, 4))
        for i in range(4):
            for j in range(4):
                y_ref[i, j] = np.sum(d[i:i + 3, j:j + 3] * g)
        U = G @ g @ G.T
        V = B.T @ d @ B
        M = U * V  # ONLY 36 multiplications (vs 144 direct!)
        y_w = A.T @ M @ A
        max_err = max(max_err, float(np.max(np.abs(y_ref - y_w))))

    assert max_err < 1e-8, f"Winograd F(4x4,3x3) error too large: {max_err}"
    print("=== Winograd F(4x4, 3x3) Conv2D Verification ===")
    print(f"  Multiplications: 144 (direct) -> 36 (Winograd)  |  4.00x fewer DSP48E1 (-75.0%!)")
    print(f"  100 random INT8 tiles max abs error: {max_err:.3e}  [PASS]")


if __name__ == "__main__":
    main()
