#!/usr/bin/env python3
"""
Graph Fourier Transform (GFT) of Cell Degree / Routing-Demand Signal on real
`ebaz_gpio_bnn12k` (`19,720` LCC cells). Projects node degrees onto the lowest
vs highest Laplacian eigenmodes to measure global vs local congestion energy!
"""
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import eigsh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"]
    n = A.shape[0]
    deg = np.asarray(A.sum(axis=1)).ravel()
    sig = deg - deg.mean()
    total_energy = float(np.dot(sig, sig))

    inv = np.where(deg > 0, 1.0 / np.sqrt(deg), 0.0)
    D = sparse.diags(inv)
    L = sparse.eye(n, format="csr") - D @ A @ D

    ev_lo, U_lo = eigsh(L, k=4, which="SM", tol=1e-2, maxiter=4000)
    ev_hi, U_hi = eigsh(L, k=4, which="LA", tol=1e-2, maxiter=4000)
    e_lo = float(np.sum((U_lo.T @ sig) ** 2)) / total_energy * 100.0
    e_hi = float(np.sum((U_hi.T @ sig) ** 2)) / total_energy * 100.0
    print(f"=== Graph Fourier Transform of Congestion: ebaz_gpio_bnn12k ({n:,} cells) ===")
    print(f"  Low-freq (8 global modes) : {e_lo:5.2f}% of degree variance (lambda in [{ev_lo.min():.5f}, {ev_lo.max():.5f}])")
    print(f"  High-freq (8 local modes) : {e_hi:5.2f}% of degree variance (lambda in [{ev_hi.min():.4f}, {ev_hi.max():.4f}])")


if __name__ == "__main__":
    main()
