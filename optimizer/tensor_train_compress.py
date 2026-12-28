#!/usr/bin/env python3
"""
Tensor-Train / Low-Rank Matrix Product Compression on a 64x64 QNN Weight Matrix.
Compresses 4,096 parameters via rank-r SVD factorization (U_r * S_r * V_r^T)
and reports exact compression ratio vs relative Frobenius reconstruction error!
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(71)
    # Realistic low-rank structured QNN layer (rank-6 signal + small noise)
    U_true = rng.normal(0, 1, size=(64, 6))
    V_true = rng.normal(0, 1, size=(6, 64))
    W = U_true @ V_true + rng.normal(0, 0.08, size=(64, 64))
    raw_params = W.size
    U, S, Vt = np.linalg.svd(W, full_matrices=False)
    print(f"=== Low-Rank / Tensor-Train Compression (64x64 QNN layer, raw={raw_params:,} params) ===")
    for r in (2, 4, 6, 8, 12):
        W_hat = (U[:, :r] * S[:r]) @ Vt[:r, :]
        params = r * (64 + 64)
        rel_err = float(np.linalg.norm(W - W_hat) / np.linalg.norm(W))
        print(f"  rank={r:2d}: params={params:4d} ({raw_params/params:4.2f}x smaller, -{(1-params/raw_params)*100:4.1f}%)  rel_err={rel_err*100:5.2f}%")


if __name__ == "__main__":
    main()
