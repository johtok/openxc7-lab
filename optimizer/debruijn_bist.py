#!/usr/bin/env python3
"""
Binary De Bruijn Sequence Generator B(2, n) for Optimal BIST Test Vectors.
Produces the mathematically SHORTEST cyclic bitstring (length 2^n) containing
every single n-bit pattern exactly once — 100% coverage for LUT4/5/6/8 BIST!
"""
from __future__ import annotations


def de_bruijn(k: int, n: int) -> list[int]:
    a = [0] * (k * n)
    seq: list[int] = []

    def db(t: int, p: int) -> None:
        if t > n:
            if n % p == 0:
                seq.extend(a[1:p + 1])
        else:
            a[t] = a[t - p]
            db(t + 1, p)
            for j in range(a[t - p] + 1, k):
                a[t] = j
                db(t + 1, t)

    db(1, 1)
    return seq


def main() -> None:
    print("=== Binary De Bruijn Sequences B(2, n) — Shortest Exhaustive BIST Stimulus ===")
    for n in (4, 6, 8):
        s = de_bruijn(2, n)
        assert len(s) == (1 << n)
        # Verify every n-bit cyclic window appears EXACTLY once
        dbl = s + s[:n - 1]
        windows = {tuple(dbl[i:i + n]) for i in range(len(s))}
        assert len(windows) == (1 << n), f"Incomplete coverage for n={n}!"
        bits_str = "".join(str(b) for b in s[:16]) + ("..." if len(s) > 16 else "")
        print(f"  B(2,{n}): len={len(s):3d} bits | unique {n}-bit patterns={len(windows):3d}/{1<<n:3d} (100.0%!) | prefix={bits_str}")


if __name__ == "__main__":
    main()
