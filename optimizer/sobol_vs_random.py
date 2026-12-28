#!/usr/bin/env python3
"""
Sobol Low-Discrepancy Sequence vs Pseudo-Random Sampling (4D Flag-Space Coverage).
Measures L2 star discrepancy & nearest-neighbor max hole radius at equal budget
(N=64 trials in [0,1]^4 — matching our Optuna/fuzz synthesis search budget!).
"""
from __future__ import annotations
import numpy as np
from scipy.stats import qmc


def max_hole_radius(pts: np.ndarray, test_pts: np.ndarray) -> float:
    # Max distance from dense random probe points to nearest sample point
    dists = np.sqrt(((test_pts[:, None, :] - pts[None, :, :]) ** 2).sum(axis=2))
    return float(dists.min(axis=1).max())


def main() -> None:
    rng = np.random.default_rng(100)
    N, D = 64, 4
    sobol = qmc.Sobol(d=D, scramble=True, seed=100).random(N)
    rand = rng.random((N, D))
    probes = rng.random((2000, D))

    d_sob = qmc.discrepancy(sobol)
    d_rnd = qmc.discrepancy(rand)
    r_sob = max_hole_radius(sobol, probes)
    r_rnd = max_hole_radius(rand, probes)

    print(f"=== Sobol vs Pseudo-Random Coverage (N={N}, D={D} synthesis space) ===")
    print(f"  Pseudo-random : L2_discrepancy={d_rnd:.5f}  max_hole_radius={r_rnd:.4f}")
    print(f"  Sobol QMC     : L2_discrepancy={d_sob:.5f}  max_hole_radius={r_sob:.4f}")
    print(f"  IMPROVEMENT   : {d_rnd/d_sob:.2f}x lower discrepancy, {(1 - r_sob/r_rnd)*100:.1f}% smaller max blind spot!")


if __name__ == "__main__":
    main()
