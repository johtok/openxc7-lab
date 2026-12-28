#!/usr/bin/env python3
"""
Abramowitz-Stegun Rational Approximation for Zero-ROM GELU Activation.
Compares exact erf-based GELU against:
  - ReLU baseline
  - Zero-ROM Abramowitz-Stegun (eq. 7.1.26, deg-5 rational) GELU
"""
from __future__ import annotations
import math
import numpy as np


def gelu_exact(x: np.ndarray) -> np.ndarray:
    return 0.5 * x * (1.0 + np.vectorize(math.erf)(x / math.sqrt(2.0)))


def erf_as(z: np.ndarray) -> np.ndarray:
    s = np.sign(z)
    az = np.abs(z)
    t = 1.0 / (1.0 + 0.3275911 * az)
    y = 1.0 - (((((1.061405429 * t - 1.453152027) * t) + 1.421413741) * t - 0.284496736) * t + 0.254829592) * t * np.exp(-az * az)
    return s * y


def main() -> None:
    x = np.linspace(-4.0, 4.0, 1024)
    y_true = gelu_exact(x)
    y_relu = np.maximum(0.0, x)
    y_as = 0.5 * x * (1.0 + erf_as(x / math.sqrt(2.0)))
    r_err = float(np.sqrt(np.mean((y_true - y_relu) ** 2)))
    a_err = float(np.sqrt(np.mean((y_true - y_as) ** 2)))
    a_max = float(np.max(np.abs(y_true - y_as)))
    print("=== Abramowitz-Stegun Rational GELU (Zero-ROM, on [-4, 4]) ===")
    print(f"  ReLU RMSE          : {r_err:.6f}")
    print(f"  A&S rational RMSE  : {a_err:.6e}  (max_err={a_max:.3e}, {r_err/a_err:,.0f}x lower RMSE!)")


if __name__ == "__main__":
    main()
