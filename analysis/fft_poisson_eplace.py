#!/usr/bin/env python3
"""
2D FFT Fast-Poisson Electrostatic Placement Solver (ePlace / DREAMPlace core).
Solves nabla^2 phi = -rho on a 128x128 FPGA die grid in O(N log N) using
Type-II Discrete Sine Transform (Dirichlet zero-boundary), producing smooth
density-spreading electric fields (Ex, Ey) with ZERO spiral search!
"""
from __future__ import annotations
import time
import numpy as np
from scipy.fft import dstn, idstn


def solve_poisson_2d(rho: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ny, nx = rho.shape
    rho_hat = dstn(rho, type=1, norm="ortho")
    ky = np.pi * (np.arange(1, ny + 1)) / (ny + 1)
    kx = np.pi * (np.arange(1, nx + 1)) / (nx + 1)
    denom = (2 * (1 - np.cos(ky)))[:, None] + (2 * (1 - np.cos(kx)))[None, :]
    phi_hat = rho_hat / np.maximum(1e-12, denom)
    phi = idstn(phi_hat, type=1, norm="ortho")
    ey, ex = np.gradient(-phi)
    return phi, ex, ey


def main() -> None:
    rng = np.random.default_rng(21)
    N = 128
    # Simulate dense IO-centroid pileup (like HeAP iter #1!)
    yy, xx = np.mgrid[0:N, 0:N]
    rho = np.exp(-((xx - N * 0.5) ** 2 + (yy - N * 0.5) ** 2) / (2 * 8.0 ** 2))
    rho = rho - rho.mean()

    t0 = time.perf_counter()
    phi, ex, ey = solve_poisson_2d(rho)
    dt = (time.perf_counter() - t0) * 1000.0
    # Discrete Laplacian residual check
    lap = (np.roll(phi, 1, 0) + np.roll(phi, -1, 0) + np.roll(phi, 1, 1) + np.roll(phi, -1, 1) - 4 * phi)
    inner = slice(2, -2)
    rel_err = float(np.linalg.norm(-lap[inner, inner] - rho[inner, inner]) / np.linalg.norm(rho[inner, inner]))
    print(f"=== 2D FFT Fast-Poisson Electrostatic Solver ({N}x{N} = {N*N:,} bins) ===")
    print(f"  Solve time: {dt:.2f} ms  |  residual={rel_err:.3e}  |  max|E|={float(np.hypot(ex, ey).max()):.3f}")


if __name__ == "__main__":
    main()
