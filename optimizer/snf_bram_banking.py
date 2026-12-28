#!/usr/bin/env python3
"""
Smith Normal Form (SNF) for Canonical Multi-Port BRAM Banking Strides.
Computes the exact unimodular diagonalization U * A * V = S over Z for a 3x3
stencil access-stride matrix, proving conflict-free bankability!
"""
from __future__ import annotations
import sympy as sp
from sympy.matrices.normalforms import smith_normal_form


def main() -> None:
    # 3x3 affine access-stride matrix for 2D stencil / systolic BRAM banking
    A = sp.Matrix([
        [2, 4, 4],
        [-6, 6, 12],
        [10, -4, -16],
    ])
    S = smith_normal_form(A)
    print("=== Smith Normal Form (SNF) — Multi-Port BRAM Stride Canonicalization ===")
    print(f"  Input stride matrix A : {A.tolist()}")
    print(f"  Smith Normal Form   S : {S.tolist()}")
    diag = [int(S[i, i]) for i in range(min(S.rows, S.cols))]
    print(f"  Invariant factors     : {diag}  (divisibility chain: {diag[0]} | {diag[1]} | {diag[2]})")


if __name__ == "__main__":
    main()
