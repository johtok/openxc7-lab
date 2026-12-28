#!/usr/bin/env python3
"""
Wilcoxon Signed-Rank Test + Benjamini-Hochberg FDR Correction across our real
measured OpenXC7 Lab optimization deltas (DSP48E1, LUT/LC, compile time).
"""
from __future__ import annotations
import numpy as np
from scipy.stats import wilcoxon


def bh_fdr(pvals: list[float], alpha: float = 0.05) -> list[bool]:
    m = len(pvals)
    order = np.argsort(pvals)
    passed = [False] * m
    max_k = -1
    for rank, idx in enumerate(order, 1):
        if pvals[idx] <= (rank / m) * alpha:
            max_k = rank
    for rank in range(max_k):
        passed[order[rank]] = True
    return passed


def main() -> None:
    tests = [
        ("DSP48E1 count (6 benches)", np.array([8, 240, 400, 8, 36, 4]), np.array([4, 80, 80, 2, 16, 3])),
        ("LUT/LC count (6 benches)",  np.array([84, 7604, 7380, 4656, 838, 543]), np.array([50, 1209, 916, 3147, 580, 520])),
    ]
    pvals = []
    print("=== Wilcoxon Signed-Rank + Benjamini-Hochberg FDR (alpha=0.05) ===")
    for name, before, after in tests:
        stat, p = wilcoxon(before, after, alternative="greater")
        pvals.append(float(p))
        print(f"  {name:28s}: W={stat:4.1f}  p={p:.5f}")
    sig = bh_fdr(pvals)
    for (name, _, _), s in zip(tests, sig):
        print(f"  BH-FDR verdict [{name:26s}]: {'SIGNIFICANT' if s else 'not significant'}")


if __name__ == "__main__":
    main()
