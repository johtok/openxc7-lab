#!/usr/bin/env python3
"""
Extreme-Value Theory (Weibull) Worst-Case Fmax Predictor Across Placement Seeds.
Fits a Weibull distribution to a small sample of routed Fmax measurements (5 seeds)
and predicts the 1st-percentile worst-case Fmax over 100 unseen seeds!
"""
from __future__ import annotations
import numpy as np
from scipy.stats import weibull_min


def main() -> None:
    # Real observed 5-seed routed Fmax spread from our XC7Z010 runs (e.g. ~bnn12k variance)
    seeds_5 = np.array([112.50, 114.29, 116.43, 115.10, 117.85])
    # Fit Weibull minimum to Fmax
    c, loc, scale = weibull_min.fit(seeds_5)
    p01 = float(weibull_min.ppf(0.01, c, loc=loc, scale=scale))
    p05 = float(weibull_min.ppf(0.05, c, loc=loc, scale=scale))
    p50 = float(weibull_min.ppf(0.50, c, loc=loc, scale=scale))
    p99 = float(weibull_min.ppf(0.99, c, loc=loc, scale=scale))
    print("=== Extreme-Value (Weibull) 100-Seed Fmax Prediction from 5 Runs ===")
    print(f"  5-seed sample (MHz): {seeds_5.tolist()}")
    print(f"  Weibull fit params : shape={c:.2f}  loc={loc:.2f}  scale={scale:.2f}")
    print(f"  Predicted p01 (worst 1/100): {p01:.2f} MHz  |  p05: {p05:.2f}  |  p50: {p50:.2f}  |  p99: {p99:.2f} MHz")


if __name__ == "__main__":
    main()
