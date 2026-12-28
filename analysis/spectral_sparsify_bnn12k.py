#!/usr/bin/env python3
"""
Spectral Graph Sparsification on real `ebaz_gpio_bnn12k` (`43,370` edges).
Randomly keeps a fraction p of edges reweighted by 1/p (unbiased Laplacian estimator)
and measures how accurately algebraic connectivity lambda_2 is preserved!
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


def lam2(A: sparse.csr_matrix) -> float:
    deg = np.asarray(A.sum(axis=1)).ravel()
    inv = np.where(deg > 0, 1.0 / np.sqrt(deg), 0.0)
    D = sparse.diags(inv)
    L = sparse.eye(A.shape[0], format="csr") - D @ A @ D
    ev = eigsh(L, k=3, which="SM", tol=1e-3, maxiter=2000, return_eigenvectors=False)
    ev = np.sort(ev)
    return float(max(0.0, ev[1]))


def main() -> None:
    p_path = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p_path)
    A = info["A_lcc"].tocoo()
    mask = A.row < A.col
    us, vs, ws = A.row[mask], A.col[mask], A.data[mask]
    n = info["n_lcc"]
    l_full = lam2(info["A_lcc"])
    print(f"=== Spectral Graph Sparsification: ebaz_gpio_bnn12k ({len(us):,} edges, lambda_2={l_full:.5f}) ===")
    rng = np.random.default_rng(86)
    for p in (0.75, 0.50, 0.30):
        keep = rng.random(len(us)) < p
        r = np.concatenate([us[keep], vs[keep]])
        c = np.concatenate([vs[keep], us[keep]])
        v = np.concatenate([ws[keep] / p, ws[keep] / p])
        As = sparse.coo_matrix((v, (r, c)), shape=(n, n)).tocsr()
        ls = lam2(As)
        print(f"  keep={int(p*100):2d}% ({int(keep.sum()):5d} edges)  |  lambda_2={ls:.5f}  (ratio={ls/max(1e-9,l_full):.2f}x)")


if __name__ == "__main__":
    main()
