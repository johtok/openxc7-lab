#!/usr/bin/env python3
"""
Pairwise (t=2) Covering Array Generator for OpenXC7 Compiler Flag Ablations.
Covers 100% of all (flag_i, val_a, flag_j, val_b) pairs across 8 binary compiler
flags in a tiny suite (vs 2^8 = 256 exhaustive builds!).
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(63)
    flags = ["factor", "offset_bcast", "csd", "pop6", "csa", "cmp", "srl", "mreg1"]
    k = len(flags)
    # Universe of all pairwise (i, a, j, b)
    uncovered = {(i, a, j, b) for i in range(k) for j in range(i + 1, k) for a in (0, 1) for b in (0, 1)}
    tot_pairs = len(uncovered)
    rows: list[list[int]] = []

    while uncovered:
        # Greedy best-of-200 random candidate row covering maximum uncovered pairs
        best_r, best_gain = None, -1
        for _ in range(200):
            cand = rng.integers(0, 2, size=k).tolist()
            gain = sum(1 for (i, a, j, b) in uncovered if cand[i] == a and cand[j] == b)
            if gain > best_gain:
                best_gain, best_r = gain, cand
        rows.append(best_r)
        uncovered = {(i, a, j, b) for (i, a, j, b) in uncovered if not (best_r[i] == a and best_r[j] == b)}

    print(f"=== Pairwise (t=2) Covering Array ({k} binary compiler flags) ===")
    print(f"  Exhaustive builds : {1<<k}  |  Covering array builds: {len(rows)} ({(1<<k)/len(rows):.1f}x fewer!)")
    print(f"  Pairwise coverage : {tot_pairs}/{tot_pairs} (100.0%!)")
    for idx, r in enumerate(rows, 1):
        print(f"    run {idx:2d}: {''.join(str(x) for x in r)}")


if __name__ == "__main__":
    main()
