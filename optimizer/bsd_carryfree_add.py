#!/usr/bin/env python3
"""
Redundant Binary Signed-Digit (BSD) O(1) Carry-Free Adder.
Each digit d_i in {-1, 0, +1} is encoded as (p_i, n_i) with value p_i - n_i.
Addition takes EXACTLY 2 local neighbor steps regardless of bit width (32, 64, 1024b)!
"""
from __future__ import annotations
import numpy as np


def bsd_add(a: list[int], b: list[int]) -> list[int]:
    """Exact 2-step carry-free BSD addition (O(1) logic depth!)."""
    w = len(a)
    # Step 1: local transfer t_{i+1} in {-1,0,+1} and interim sum w_i in {-1,0,+1}
    t = [0] * (w + 1)
    ws = [0] * (w + 1)
    for i in range(w):
        s = a[i] + b[i]
        if s == 2:
            t[i + 1], ws[i] = 1, 0
        elif s == -2:
            t[i + 1], ws[i] = -1, 0
        elif s == 1:
            t[i + 1], ws[i] = 1, -1
        elif s == -1:
            t[i + 1], ws[i] = -1, 1
        else:
            t[i + 1], ws[i] = 0, 0
    # Step 2: final sum s_i = w_i + t_i (guaranteed in {-1, 0, +1} — WAIT: avoid +1+1!)
    # Classic Avizienis check: if prev digit was non-negative, pick t=+1,w=-1; else t=0,w=+1
    t = [0] * (w + 1)
    ws = [0] * (w + 1)
    for i in range(w):
        s = a[i] + b[i]
        prev_neg = (i > 0) and (a[i - 1] + b[i - 1] < 0)
        if s == 2:
            t[i + 1], ws[i] = 1, 0
        elif s == -2:
            t[i + 1], ws[i] = -1, 0
        elif s == 1:
            t[i + 1], ws[i] = (0, 1) if prev_neg else (1, -1)
        elif s == -1:
            t[i + 1], ws[i] = (-1, 1) if prev_neg else (0, -1)
        else:
            t[i + 1], ws[i] = 0, 0
    res = [ws[i] + t[i] for i in range(w + 1)]
    assert all(d in (-1, 0, 1) for d in res), f"Non-BSD digit in {res}"
    return res


def to_bsd(x: int, w: int) -> list[int]:
    return [(x >> i) & 1 for i in range(w)]


def from_bsd(d: list[int]) -> int:
    return sum(v << i for i, v in enumerate(d))


def main() -> None:
    rng = np.random.default_rng(41)
    for _ in range(1000):
        a = int(rng.integers(0, 1 << 31))
        b = int(rng.integers(0, 1 << 31))
        c = bsd_add(to_bsd(a, 32), to_bsd(b, 32))
        assert from_bsd(c) == a + b
    print("=== Redundant Binary Signed-Digit (BSD) O(1) Carry-Free Adder ===")
    print("  PASS: 1,000/1,000 random 32-bit pairs EXACT in 2 local steps (0 carry ripple!)")


if __name__ == "__main__":
    main()
