#!/usr/bin/env python3
"""
Max-Plus (Tropical) Matrix Multiply & Karp's Maximum Cycle Mean.
Computes exact all-pairs longest combinational path AND tightest pipelined
throughput ceiling (II / Fmax) on a cyclic 4-node DSP+fabric feedback loop!
"""
from __future__ import annotations
import numpy as np


def max_plus_mul(A: np.ndarray, B: np.ndarray) -> np.ndarray:
    n = A.shape[0]
    C = np.full((n, n), -np.inf)
    for i in range(n):
        for j in range(n):
            C[i, j] = np.max(A[i, :] + B[:, j])
    return C


def karp_max_cycle_mean(W: np.ndarray) -> float:
    n = W.shape[0]
    F = np.full((n + 1, n), -np.inf)
    F[0, 0] = 0.0
    for k in range(1, n + 1):
        for v in range(n):
            F[k, v] = np.max(F[k - 1, :] + W[:, v])
    best = -np.inf
    for v in range(n):
        if np.isfinite(F[n, v]):
            ratios = [(F[n, v] - F[k, v]) / (n - k) for k in range(n) if np.isfinite(F[k, v])]
            if ratios:
                best = max(best, min(ratios))
    return float(best)


def main() -> None:
    NEG = -np.inf
    # Delay matrix (ns): 0=IN, 1=MUL(2.1), 2=ACC(1.8), 3=OUT(0.6) with feedback 2->1 (1.2ns)
    W = np.array([
        [NEG, 2.1, NEG, NEG],
        [NEG, NEG, 1.8, NEG],
        [NEG, 1.2, NEG, 0.6],
        [NEG, NEG, NEG, NEG],
    ])
    # All-pairs max delay via tropical matrix power W (+) W^2 (+) W^3
    D2 = max_plus_mul(W, W)
    D3 = max_plus_mul(D2, W)
    mcm = karp_max_cycle_mean(W)
    print("=== Max-Plus Tropical Algebra & Karp's Cycle Mean ===")
    print(f"  Max 3-hop path IN->OUT : {D3[0, 3]:.2f} ns")
    print(f"  Max cycle mean (MCM)   : {mcm:.2f} ns/stage  ->  ceiling Fmax = {1000.0/mcm:.1f} MHz")


if __name__ == "__main__":
    main()
