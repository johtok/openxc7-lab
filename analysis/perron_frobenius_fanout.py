#!/usr/bin/env python3
"""
Perron-Frobenius Eigenvector Centrality on `ebaz_gpio_bnn12k` (`19,720` LCC cells).
Ranks the highest-centrality bottleneck cells (combining degree AND neighbor
importance) to guide targeted replication in `split_fanout.cc`!
"""
from __future__ import annotations
import sys
import time
from pathlib import Path
import numpy as np
from scipy.sparse.linalg import eigsh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"]
    t0 = time.monotonic()
    evals, evecs = eigsh(A, k=1, which="LA", tol=1e-3, maxiter=2000)
    pf = np.abs(evecs[:, 0])
    dt = time.monotonic() - t0
    deg = np.asarray(A.sum(axis=1)).ravel()
    top = np.argsort(pf)[::-1][:8]
    print(f"=== Perron-Frobenius Centrality: ebaz_gpio_bnn12k (lambda_max={evals[0]:.2f}, {dt:.2f}s) ===")
    for rank, idx in enumerate(top, 1):
        print(f"  #{rank}: cell_idx={idx:5d}  PF_score={pf[idx]:.5f}  weighted_deg={deg[idx]:6.2f}")


if __name__ == "__main__":
    main()
