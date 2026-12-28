#!/usr/bin/env python3
"""
Exact Beta-Binomial / Clopper-Pearson Reliability Lower Confidence Bounds
for our live EBAZ4205 PL reload soak tests (zero failures observed!).
"""
from __future__ import annotations
from scipy.stats import beta


def main() -> None:
    print("=== Beta-Binomial 95% One-Sided Lower Confidence Bound (0 failures) ===")
    for n, note in [
        (20, "verified live EBAZ4205 soak (20/20 PASS)"),
        (50, "projected 50/50 soak"),
        (100, "projected 100/100 soak"),
        (250, "projected 250/250 soak"),
    ]:
        # Jeffreys / uniform Beta(1, 1) posterior with n successes, 0 failures -> Beta(n+1, 1)
        lcb_bayes = float(beta.ppf(0.05, n + 1, 1))
        # Exact Clopper-Pearson one-sided 95% LCB: 0.05^(1/n)
        lcb_cp = 0.05 ** (1.0 / n)
        print(f"  {n:3d}/{n:<3d} PASS  |  Bayes 95% LCB={lcb_bayes*100:5.2f}%  |  Clopper-Pearson 95% LCB={lcb_cp*100:5.2f}%  ({note})")


if __name__ == "__main__":
    main()
