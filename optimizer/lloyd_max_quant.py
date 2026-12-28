#!/usr/bin/env python3
"""
Lloyd-Max Non-Uniform 16-Level (4-bit) Quantizer vs Uniform INT4
on 10,000 Gaussian ML activations!
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(82)
    x = rng.normal(0.0, 1.0, size=10000)

    # 1. Uniform INT4 (16 levels spanning [-3.5, +3.5])
    step = 7.0 / 15.0
    y_uni = np.clip(np.round((x + 3.5) / step), 0, 15) * step - 3.5
    rmse_uni = float(np.sqrt(np.mean((x - y_uni) ** 2)))

    # 2. Lloyd-Max 1D k-means iterations (16 optimal centroids)
    centroids = np.linspace(-2.5, 2.5, 16)
    for _ in range(30):
        idx = np.argmin(np.abs(x[:, None] - centroids[None, :]), axis=1)
        for k in range(16):
            m = idx == k
            if np.any(m):
                centroids[k] = x[m].mean()
    idx = np.argmin(np.abs(x[:, None] - centroids[None, :]), axis=1)
    y_lm = centroids[idx]
    rmse_lm = float(np.sqrt(np.mean((x - y_lm) ** 2)))

    print("=== Lloyd-Max Non-Uniform 4-bit Quantizer vs Uniform INT4 (N=10,000 Gaussian) ===")
    print(f"  Uniform INT4 RMSE : {rmse_uni:.5f}")
    print(f"  Lloyd-Max    RMSE : {rmse_lm:.5f}  ({rmse_uni/rmse_lm:.2f}x lower RMSE, same 4 bits!)")


if __name__ == "__main__":
    main()
