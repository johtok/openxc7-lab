#!/usr/bin/env python3
"""
Statistical Static Timing Analysis (SSTA) — Clark's Analytic Max of Gaussians.
Computes exact mean & std of max(A, B) for two converging timing paths without
Monte Carlo, verified against 100,000 random samples!
"""
from __future__ import annotations
import math
import numpy as np
from scipy.stats import norm


def clark_max(mu1: float, s1: float, mu2: float, s2: float, rho: float = 0.0):
    a = math.sqrt(max(1e-18, s1 * s1 + s2 * s2 - 2.0 * rho * s1 * s2))
    alpha = (mu1 - mu2) / a
    phi = float(norm.pdf(alpha))
    Phi = float(norm.cdf(alpha))
    mu = mu1 * Phi + mu2 * (1.0 - Phi) + a * phi
    m2 = (mu1 * mu1 + s1 * s1) * Phi + (mu2 * mu2 + s2 * s2) * (1.0 - Phi) + (mu1 + mu2) * a * phi
    var = max(0.0, m2 - mu * mu)
    return mu, math.sqrt(var)


def main() -> None:
    rng = np.random.default_rng(93)
    mu1, s1, mu2, s2 = 7.80, 0.45, 7.65, 0.55  # 2 converging ~120 MHz paths
    mu_c, sd_c = clark_max(mu1, s1, mu2, s2)
    A = rng.normal(mu1, s1, size=100000)
    B = rng.normal(mu2, s2, size=100000)
    M = np.maximum(A, B)
    print("=== SSTA Clark's Analytic Max of 2 Converging Paths (ns) ===")
    print(f"  Path A ~ N({mu1}, {s1}^2), Path B ~ N({mu2}, {s2}^2)")
    print(f"  Clark analytic : mean={mu_c:.4f} ns  std={sd_c:.4f} ns")
    print(f"  Monte Carlo 100k: mean={M.mean():.4f} ns  std={M.std():.4f} ns  (delta={abs(mu_c-M.mean()):.4f} ns!)")


if __name__ == "__main__":
    main()
