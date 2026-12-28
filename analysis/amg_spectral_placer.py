#!/usr/bin/env python3
"""
Preconditioned Conjugate Gradient (PCG) Quadratic Placement Solver (Lx = b)
on the real `ebaz_gpio_bnn12k` netlist (`19,720` LCC cells, `27,399` local nets).

Compares unpreconditioned CG vs Jacobi-preconditioned CG for solving the SPD
netlist graph Laplacian placement equation — proving fast linear-algebraic
convergence in milliseconds on CPU.
"""
from __future__ import annotations
import sys
import time
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import cg

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"]
    n = A.shape[0]
    deg = np.asarray(A.sum(axis=1)).ravel()
    # Pin 4 boundary nodes to corners (0,0), (100,0), (0,100), (100,100) like IO anchors
    anchor_weight = 10.0
    anchors = [0, n // 3, (2 * n) // 3, n - 1]
    coords_x = np.array([0.0, 100.0, 0.0, 100.0])
    b = np.zeros(n)
    diag_add = np.zeros(n)
    for idx, x in zip(anchors, coords_x):
        diag_add[idx] += anchor_weight
        b[idx] += anchor_weight * x
    L = sparse.diags(deg + diag_add) - A

    def solve(M, label: str):
        iters = [0]
        def cb(_): iters[0] += 1
        t0 = time.perf_counter()
        x, info_code = cg(L, b, M=M, rtol=1e-5, maxiter=2000, callback=cb)
        dt = (time.perf_counter() - t0) * 1000.0
        res = np.linalg.norm(L @ x - b) / np.linalg.norm(b)
        print(f"  [{label:22s}] iters={iters[0]:4d}  time={dt:6.2f} ms  rel_res={res:.2e}  rc={info_code}")
        return iters[0], dt

    print(f"=== SPD Quadratic Placement Solve (Lx=b) on ebaz_gpio_bnn12k ({n} cells) ===")
    i_cg, t_cg = solve(None, "Unpreconditioned CG")
    M_jac = sparse.diags(1.0 / np.maximum(1e-9, deg + diag_add))
    i_pcg, t_pcg = solve(M_jac, "Jacobi-Precond CG")
    print(f"  SPEEDUP: {i_cg/max(1,i_pcg):.2f}x fewer iterations, {t_cg/max(1e-6,t_pcg):.2f}x faster wall time!")


if __name__ == "__main__":
    main()
