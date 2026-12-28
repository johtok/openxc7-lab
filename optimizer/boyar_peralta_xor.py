#!/usr/bin/env python3
"""
Boyar-Peralta Style Greedy F2 Common-Subexpression XOR Cancellation.

Minimizes total 2-input XOR gates for a binary linear transform y = M * x (mod 2)
by iteratively extracting the most frequent shared pair (u_i ^ u_j).
Verifies exact GF(2) equivalence across 200 random input vectors.
"""
from __future__ import annotations
from collections import Counter
import numpy as np


def main() -> None:
    rng = np.random.default_rng(22)
    rows, cols = 24, 16
    M = rng.integers(0, 2, size=(rows, cols), dtype=np.uint8)
    # Direct XOR count = sum(row_weight - 1)
    direct_xors = int(sum(max(0, int(r.sum()) - 1) for r in M))

    # Maintain active term sets per row; iteratively factor most common pair
    sets = [set(int(j) for j in np.where(M[i] == 1)[0]) for i in range(rows)]
    ops: list[tuple[int, int, int]] = []  # (new_id, a, b)
    next_id = cols
    while True:
        pair_cnt: Counter[tuple[int, int]] = Counter()
        for s in sets:
            lst = sorted(s)
            for i in range(len(lst)):
                for j in range(i + 1, len(lst)):
                    pair_cnt[(lst[i], lst[j])] += 1
        if not pair_cnt:
            break
        (a, b), freq = pair_cnt.most_common(1)[0]
        if freq < 2:
            break
        nid = next_id
        next_id += 1
        ops.append((nid, a, b))
        for s in sets:
            if a in s and b in s:
                s.remove(a); s.remove(b); s.add(nid)

    bp_xors = len(ops) + sum(max(0, len(s) - 1) for s in sets)

    # Exact GF(2) equivalence verification on 200 random inputs
    for _ in range(200):
        x = rng.integers(0, 2, size=(cols,), dtype=np.uint8)
        y_ref = (M @ x) & 1
        vals = {i: int(x[i]) for i in range(cols)}
        for nid, a, b in ops:
            vals[nid] = vals[a] ^ vals[b]
        y_bp = np.array([sum(vals[k] for k in s) & 1 for s in sets], dtype=np.uint8)
        assert np.array_equal(y_ref, y_bp), "Boyar-Peralta mismatch!"

    print(f"=== Boyar-Peralta F2 XOR Cancellation ({rows}x{cols} binary matrix) ===")
    print(f"  Direct XOR gates : {direct_xors}")
    print(f"  Factored XORs    : {bp_xors} ({len(ops)} shared CSE pairs)")
    print(f"  SAVINGS          : {direct_xors - bp_xors} XOR gates (-{(1 - bp_xors/direct_xors)*100:.1f}%, 200/200 GF(2) exact!)")


if __name__ == "__main__":
    main()
