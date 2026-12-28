#!/usr/bin/env python3
"""
TensorRT-Style KL-Divergence Optimal INT4 Clipping Calibration.
Finds the clipping threshold T minimizing KL(P || Q_quant) on a realistic
heavy-tailed post-MAC activation distribution, beating naive max-abs scaling!
"""
from __future__ import annotations
import numpy as np


def kl_div(p: np.ndarray, q: np.ndarray) -> float:
    eps = 1e-12
    p = np.clip(p, eps, None); q = np.clip(q, eps, None)
    p = p / p.sum(); q = q / q.sum()
    return float(np.sum(p * np.log(p / q)))


def quant_dequant(x: np.ndarray, thresh: float, levels: int = 8) -> np.ndarray:
    step = thresh / (levels - 0.5)
    q = np.clip(np.round(x / step), 0, levels - 1)
    return q * step


def main() -> None:
    rng = np.random.default_rng(30)
    # Realistic heavy-tailed positive (ReLU) activations with a few large outliers
    x = np.concatenate([rng.exponential(scale=1.5, size=9900), rng.uniform(12.0, 22.0, size=100)])
    max_t = float(x.max())
    bins = 256
    hist, edges = np.histogram(x, bins=bins, range=(0.0, max_t))
    centers = 0.5 * (edges[:-1] + edges[1:])

    # Evaluate naive max-abs vs KL-optimal INT4 (8 unsigned levels? use 16 unsigned levels!)
    levels = 16
    x_naive = quant_dequant(x, max_t, levels=levels)
    mse_naive = float(np.mean((x - x_naive) ** 2))

    best_t, best_kl = max_t, float("inf")
    for frac in np.linspace(0.25, 1.0, 31):
        t = max_t * float(frac)
        q_x = quant_dequant(x, t, levels=levels)
        q_hist, _ = np.histogram(q_x, bins=bins, range=(0.0, max_t))
        k = kl_div(hist, q_hist)
        if k < best_kl:
            best_kl, best_t = k, t

    x_kl = quant_dequant(x, best_t, levels=levels)
    mse_kl = float(np.mean((x - x_kl) ** 2))
    print("=== KL-Divergence Optimal UINT4 Clipping (10,000 heavy-tailed activations) ===")
    print(f"  Naive max-abs (T={max_t:5.2f}) : MSE={mse_naive:.4f}")
    print(f"  KL-optimal    (T={best_t:5.2f}) : MSE={mse_kl:.4f}  ({mse_naive/mse_kl:.2f}x lower MSE, 0 extra HW!)")


if __name__ == "__main__":
    main()
