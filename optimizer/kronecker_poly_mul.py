#!/usr/bin/env python3
"""
Kronecker Substitution: Pack Two Polynomial Multiplications into ONE Integer Multiply!
For degree-3 non-negative coefficient polynomials A(x), B(x) with coeffs in [0..15]:
  Max output coeff = 4 * 15 * 15 = 900 < 2^10 = 1024  =>  pack stride = 10 bits!
  Compute C(x) = A(x) * B(x) using ONE integer multiply A(2^10) * B(2^10)!
"""
from __future__ import annotations
import numpy as np


def poly_mul_kronecker(a: np.ndarray, b: np.ndarray, stride: int = 10) -> np.ndarray:
    a_int = sum(int(c) << (stride * i) for i, c in enumerate(a))
    b_int = sum(int(c) << (stride * i) for i, c in enumerate(b))
    c_int = a_int * b_int  # ONE single integer multiply!
    mask = (1 << stride) - 1
    out_len = len(a) + len(b) - 1
    return np.array([(c_int >> (stride * i)) & mask for i in range(out_len)], dtype=np.int64)


def main() -> None:
    rng = np.random.default_rng(7)
    for _ in range(200):
        a = rng.integers(0, 16, size=4)
        b = rng.integers(0, 16, size=4)
        ref = np.convolve(a, b)
        got = poly_mul_kronecker(a, b, stride=10)
        assert np.array_equal(ref, got), f"Kronecker mismatch: {ref} vs {got}"
    print("=== Kronecker Substitution (Degree-3 Polynomial Multiply -> 1 Integer Mul) ===")
    print("  PASS: 200/200 random polynomials EXACT (16 term muls -> 1 packed integer mul!)")


if __name__ == "__main__":
    main()
