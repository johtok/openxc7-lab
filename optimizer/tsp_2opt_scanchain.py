#!/usr/bin/env python3
"""
2-opt TSP Scan-Chain Ordering for 80 DSP48E1 `grp_red` XOR Reduction Taps.
Minimizes total Manhattan (L1) wirelength visiting all 80 DSP48E1 sites on a
2-column XC7Z010 layout vs naive RTL generation order!
"""
from __future__ import annotations
import numpy as np


def tour_len(pts: np.ndarray, order: list[int]) -> float:
    tot = 0.0
    for i in range(len(order) - 1):
        a, b = pts[order[i]], pts[order[i + 1]]
        tot += float(abs(a[0] - b[0]) + abs(a[1] - b[1]))
    return tot


def main() -> None:
    rng = np.random.default_rng(85)
    # 80 DSP48E1 sites across 2 vertical columns (like XC7Z010!)
    col0 = np.column_stack([np.full(40, 20.0), np.linspace(0, 99, 40)])
    col1 = np.column_stack([np.full(40, 80.0), np.linspace(0, 99, 40)])
    pts = np.vstack([col0, col1])
    # Arbitrary RTL generation order (shuffled)
    order = rng.permutation(80).tolist()
    init_len = tour_len(pts, order)

    # 2-opt local search
    improved = True
    while improved:
        improved = False
        for i in range(1, len(order) - 2):
            for j in range(i + 1, len(order) - 1):
                a, b = pts[order[i - 1]], pts[order[i]]
                c, d = pts[order[j]], pts[order[j + 1]]
                before = abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(c[0] - d[0]) + abs(c[1] - d[1])
                after = abs(a[0] - c[0]) + abs(a[1] - c[1]) + abs(b[0] - d[0]) + abs(b[1] - d[1])
                if after < before - 1e-9:
                    order[i:j + 1] = reversed(order[i:j + 1])
                    improved = True
    opt_len = tour_len(pts, order)
    print("=== 2-opt TSP Scan-Chain Ordering (80 DSP48E1 XOR reduction taps) ===")
    print(f"  Initial RTL order : {init_len:7.1f} tile-units")
    print(f"  2-opt TSP order   : {opt_len:7.1f} tile-units  (-{(1 - opt_len/init_len)*100:.1f}% wirelength!)")


if __name__ == "__main__":
    main()
