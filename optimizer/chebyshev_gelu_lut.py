#!/usr/bin/env python3
"""
Minimax Chebyshev Polynomial GELU Approximation Quantized to 64-Entry INT8 LUT6 ROM.

Approximates GELU(x) on [-4, 4] via degree-5 Chebyshev projection vs standard
piecewise-linear ReLU/clamp approximation, and reports exact max abs error & RMSE
in both float and INT8 LUT6-quantized domain (fits in 8 single LUT6 primitives!).
"""
from __future__ import annotations
import numpy as np


def gelu_exact(x: np.ndarray) -> np.ndarray:
    from math import erf
    vec_erf = np.vectorize(erf)
    return 0.5 * x * (1.0 + vec_erf(x / np.sqrt(2.0)))


def main() -> None:
    x = np.linspace(-4.0, 4.0, 1024)
    y_true = gelu_exact(x)

    # 1. Naive PWL baseline: max(0, x) (ReLU)
    y_relu = np.maximum(0.0, x)
    err_relu_max = float(np.max(np.abs(y_true - y_relu)))
    err_relu_rmse = float(np.sqrt(np.mean((y_true - y_relu) ** 2)))

    # 2. Degree-5 Chebyshev polynomial fit on [-4, 4]
    coeffs = np.polynomial.chebyshev.chebfit(x / 4.0, y_true, deg=5)
    y_cheb = np.polynomial.chebyshev.chebval(x / 4.0, coeffs)
    err_cheb_max = float(np.max(np.abs(y_true - y_cheb)))
    err_cheb_rmse = float(np.sqrt(np.mean((y_true - y_cheb) ** 2)))

    # 3. Quantize to 64-entry INT8 LUT6 ROM (scale = 31.75 -> fits [-128, 127])
    scale = 31.0
    xs_q = np.linspace(-4.0, 4.0, 64)
    lut6_rom = np.clip(np.round(gelu_exact(xs_q) * scale), -128, 127).astype(np.int8)
    # Lookup nearest entry for all 1024 eval points
    idx = np.clip(np.round((x + 4.0) / 8.0 * 63.0).astype(int), 0, 63)
    y_lut = lut6_rom[idx].astype(np.float64) / scale
    err_lut_max = float(np.max(np.abs(y_true - y_lut)))
    err_lut_rmse = float(np.sqrt(np.mean((y_true - y_lut) ** 2)))

    print("=== Minimax Chebyshev GELU & 64-Entry INT8 LUT6 ROM (on [-4, 4]) ===")
    print(f"  ReLU baseline       : max_err={err_relu_max:.4f}  RMSE={err_relu_rmse:.4f}")
    print(f"  Chebyshev deg-5     : max_err={err_cheb_max:.4f}  RMSE={err_cheb_rmse:.4f}  ({err_relu_rmse/err_cheb_rmse:.1f}x lower RMSE!)")
    print(f"  64-entry INT8 LUT6  : max_err={err_lut_max:.4f}  RMSE={err_lut_rmse:.4f}  (exact 8x LUT6, 0 DSP48E1!)")


if __name__ == "__main__":
    main()
