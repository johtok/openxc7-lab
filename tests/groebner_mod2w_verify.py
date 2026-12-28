#!/usr/bin/env python3
"""
Symbolic Polynomial / Groebner-Style Equivalence Proofs over Z[x] (Zero Bit-Blasting!).
Uses `sympy` polynomial canonicalization (ideal membership of LHS - RHS == 0) to
symbolically prove Karatsuba, Gauss complex mul, and Winograd F(2x2, 3x3) exact!
"""
from __future__ import annotations
import time
import sympy as sp


def main() -> None:
    print("=== Symbolic Polynomial (Groebner-Style) Equivalence Proofs ===")
    t0 = time.perf_counter()

    # 1. Karatsuba 2-limb identity: (a0 + B*a1)(b0 + B*b1) == z0 + B*mid + B^2*z2
    a0, a1, b0, b1, B = sp.symbols("a0 a1 b0 b1 B")
    z0, z2 = a0 * b0, a1 * b1
    z1 = (a0 + a1) * (b0 + b1)
    mid = z1 - z0 - z2
    diff_k = sp.expand((a0 + B * a1) * (b0 + B * b1) - (z0 + B * mid + B**2 * z2))
    assert diff_k == 0
    print("  [ZERO IDEAL] Karatsuba (a0+Ba1)(b0+Bb1) - (z0+B(z1-z0-z2)+B^2z2) == 0")

    # 2. Gauss complex multiply: (a + ib)(c + id) == (k1 - k3) + i(k1 + k2)
    a, b, c, d = sp.symbols("a b c d")
    k1 = c * (a + b)
    k2 = a * (d - c)
    k3 = b * (c + d)
    assert sp.expand((a * c - b * d) - (k1 - k3)) == 0
    assert sp.expand((a * d + b * c) - (k1 + k2)) == 0
    print("  [ZERO IDEAL] Gauss cmul re=(k1-k3), im=(k1+k2) == 0")

    # 3. Winograd F(2x2, 3x3) scaled by 4 (matrix polynomial identity!)
    D = sp.Matrix(4, 4, lambda i, j: sp.Symbol(f"d{i}{j}"))
    g = sp.Matrix(3, 3, lambda i, j: sp.Symbol(f"g{i}{j}"))
    G = sp.Matrix([[2, 0, 0], [1, 1, 1], [1, -1, 1], [0, 0, 2]])
    BT = sp.Matrix([[1, 0, -1, 0], [0, 1, 1, 0], [0, -1, 1, 0], [0, 1, 0, -1]])
    AT = sp.Matrix([[1, 1, 1, 0], [0, 1, -1, -1]])
    Y_wino = AT * ((G * g * G.T).multiply_elementwise(BT * D * BT.T)) * AT.T
    for i in range(2):
        for j in range(2):
            direct = sum(D[i + r, j + s] * g[r, s] for r in range(3) for s in range(3))
            assert sp.expand(Y_wino[i, j] - 4 * direct) == 0
    print("  [ZERO IDEAL] Winograd F(2x2,3x3) Y_wino - 4*Y_direct == 0 (all 4 outputs!)")

    # 4. DSP48E1 offset-binary identity: (w + off)*x - off*x == w*x
    w, x, off = sp.symbols("w x off")
    assert sp.expand(((w + off) * x - off * x) - w * x) == 0
    print("  [ZERO IDEAL] DSP48E1 offset-binary ((w+off)*x - off*x) - w*x == 0")

    dt = (time.perf_counter() - t0) * 1000.0
    print(f"\nALL 4/4 SYMBOLIC POLYNOMIAL PROOFS EXACT in {dt:.2f} ms (valid for ALL bit widths!)")


if __name__ == "__main__":
    main()
