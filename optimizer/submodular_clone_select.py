#!/usr/bin/env python3
"""
Submodular Greedy (1 - 1/e) Fanout-Cloning / MREG Selection Under LUT Budget.
Maximizes covered slack-critical paths subject to budget K <= 4 clones, and
compares greedy marginal-gain selection against exact brute-force optimum!
"""
from __future__ import annotations
import itertools


def main() -> None:
    # 10 candidate high-fanout nets, each covering a subset of 18 critical paths
    nets = [
        {0, 1, 2, 3, 4},
        {3, 4, 5, 6, 7},
        {7, 8, 9, 10},
        {0, 5, 11, 12},
        {11, 12, 13, 14},
        {1, 6, 15, 16},
        {13, 14, 15, 17},
        {2, 8, 16, 17},
        {9, 10, 13},
        {4, 14, 17},
    ]
    K = 4

    # Greedy submodular selection (provable >= (1 - 1/e) = 63.2% of OPT)
    covered: set[int] = set()
    chosen: list[int] = []
    for _ in range(K):
        best_i = max((i for i in range(len(nets)) if i not in chosen),
                     key=lambda i: len(nets[i] - covered))
        chosen.append(best_i)
        covered |= nets[best_i]

    # Exact brute-force optimum
    opt_cov = 0
    opt_set = ()
    for comb in itertools.combinations(range(len(nets)), K):
        u = set().union(*(nets[i] for i in comb))
        if len(u) > opt_cov:
            opt_cov, opt_set = len(u), comb

    print(f"=== Submodular Greedy Fanout-Clone Selection (K={K} clones, 18 critical paths) ===")
    print(f"  Greedy chosen   : {chosen}  -> covers {len(covered)}/18 paths")
    print(f"  Exact brute OPT : {list(opt_set)}  -> covers {opt_cov}/18 paths")
    print(f"  Approximation   : {len(covered)/opt_cov*100:.1f}% of global OPT (theory >= 63.2%)")


if __name__ == "__main__":
    main()
