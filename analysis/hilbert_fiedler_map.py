#!/usr/bin/env python3
"""
Hilbert Space-Filling Curve Mapper for Fiedler Spectral Placement.

Takes real `ebaz_gpio_bnn12k` (`19,720` LCC cells, `27,399` local nets), sorts
cells by their Fiedler eigenvector, maps the 1D order onto a 2D Hilbert curve,
and compares total Manhattan (L1) wirelength vs random 2D placement!
"""
from __future__ import annotations
import sys
import time
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import eigsh

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def d2xy(order: int, d: int) -> tuple[int, int]:
    """Convert Hilbert distance d to 2D (x, y) in [0, 2^order)^2."""
    n = 1 << order
    x = y = 0
    t = d
    s = 1
    while s < n:
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        if ry == 0:
            if rx == 1:
                x = s - 1 - x
                y = s - 1 - y
            x, y = y, x
        x += s * rx
        y += s * ry
        t //= 4
        s *= 2
    return x, y


def hpwl(local_nets: list[list[int]], idx_map: np.ndarray, xs: np.ndarray, ys: np.ndarray) -> float:
    total = 0.0
    for net in local_nets:
        m = [idx_map[u] for u in net if idx_map[u] >= 0]
        if len(m) < 2:
            continue
        nx = xs[m]; ny = ys[m]
        total += float((nx.max() - nx.min()) + (ny.max() - ny.min()))
    return total


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"]
    n = A.shape[0]
    deg = np.asarray(A.sum(axis=1)).ravel()
    inv_sqrt = np.where(deg > 0, 1.0 / np.sqrt(deg), 0.0)
    D_inv = sparse.diags(inv_sqrt)
    L = sparse.eye(n, format="csr") - D_inv @ A @ D_inv

    t0 = time.monotonic()
    evals, evecs = eigsh(L, k=4, which="SM", tol=1e-3, maxiter=2000)
    fiedler = evecs[:, np.argsort(evals)[1]]
    perm = np.argsort(fiedler)

    # Map to 256x256 Hilbert grid, then scale to ~100x100 XC7Z010 die
    hilb_order = 8
    step = (1 << (2 * hilb_order)) / n
    hx = np.zeros(n); hy = np.zeros(n)
    for rank, cell_i in enumerate(perm):
        x, y = d2xy(hilb_order, int(rank * step))
        hx[cell_i] = x * (100.0 / 256.0)
        hy[cell_i] = y * (100.0 / 256.0)
    dt = time.monotonic() - t0

    # Random baseline
    rng = np.random.default_rng(0)
    rx = rng.uniform(0, 100.0, size=n)
    ry = rng.uniform(0, 100.0, size=n)

    w_rand = hpwl(info["local_nets"], info["idx_map"], rx, ry)
    w_hilb = hpwl(info["local_nets"], info["idx_map"], hx, hy)
    print(f"=== Hilbert Space-Filling Curve Fiedler Placement: ebaz_gpio_bnn12k ({n} cells, {dt:.2f}s) ===")
    print(f"  Random 2D HPWL         : {w_rand:,.0f} tile-units")
    print(f"  Hilbert-Fiedler HPWL   : {w_hilb:,.0f} tile-units")
    print(f"  WIRELENGTH REDUCTION   : {(1 - w_hilb/w_rand)*100:.1f}% shorter total Manhattan HPWL!")


if __name__ == "__main__":
    main()
