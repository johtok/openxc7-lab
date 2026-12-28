#!/usr/bin/env python3
"""
2-adic Hensel / Newton Lifting for Exact Modular Inverse mod 2^32
+ 2-adic valuation v_2(x) trailing-zero power-of-2 shift extraction.
Computes a^-1 mod 2^32 in 5 multiply-adds (zero division!).
"""
from __future__ import annotations
import numpy as np


def inv_mod_2_32(a: int) -> int:
    assert a & 1, "a must be odd"
    x = a & 0xFFFFFFFF  # exact mod 2^3 (actually mod 8!)
    for _ in range(5):
        x = (x * (2 - a * x)) & 0xFFFFFFFF
    return x


def v2(n: int) -> int:
    return (n & -n).bit_length() - 1 if n != 0 else 0


def main() -> None:
    rng = np.random.default_rng(11)
    for _ in range(1000):
        a = int(rng.integers(0, 1 << 31)) * 2 + 1
        inv = inv_mod_2_32(a)
        assert (a * inv) & 0xFFFFFFFF == 1, f"Hensel failed for {a}"

    print("=== 2-adic Hensel Inverse (mod 2^32) + v_2 Shift Factoring ===")
    print("  PASS: 1,000/1,000 random odd 32-bit integers exact (a * inv == 1 mod 2^32 in 5 steps!)")
    for c in (12, 24, 40, 80, 96, 120):
        s = v2(c)
        print(f"  const={c:3d} = {c >> s:2d} << {s}  (free v_2={s}-bit wire shift!)")


if __name__ == "__main__":
    main()
