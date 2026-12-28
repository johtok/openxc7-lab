#!/usr/bin/env python3
"""
Bootstrapped 95% Confidence Interval for Geometric-Mean QoR Improvement
across our real measured OpenXC7 Lab optimization passes.
"""
from __future__ import annotations
import numpy as np


def bootstrap_geomean_ci(ratios: np.ndarray, n_boot: int = 10000, seed: int = 86):
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(ratios), size=(n_boot, len(ratios)))
    gms = np.exp(np.mean(np.log(ratios[idx]), axis=1))
    lo, hi = np.percentile(gms, [2.5, 97.5])
    return float(np.exp(np.mean(np.log(ratios)))), float(lo), float(hi)


def main() -> None:
    print("=== Bootstrapped 95% CI on Geometric-Mean QoR (10,000 resamples) ===")
    # Real measured ratios (new / baseline — lower is better!)
    datasets = [
        ("DSP48E1 reduction (factor, u2, u1, egglog_v4, wino, karatsuba)",
         np.array([4/8, 80/240, 80/400, 2/8, 16/36, 3/4])),
        ("Physical LUT/LC (bnn_pop4, qnn_4pass, kws_stack, requant_stack)",
         np.array([3147/4656, 580/838, 520/543, 154/159])),
        ("Compile/legal time (c12k_noc4_legal, parallel_8seed, kdtree)",
         np.array([29.30/218.89, 26.74/188.78, 0.49/2.05])),
    ]
    for label, arr in datasets:
        gm, lo, hi = bootstrap_geomean_ci(arr)
        print(f"  {label}")
        print(f"     geomean={gm:.3f}x ({(1-gm)*100:+.1f}%)  |  95% CI = [{lo:.3f}x, {hi:.3f}x]")


if __name__ == "__main__":
    main()
