#!/usr/bin/env python3
"""
Forman Discrete Ricci Curvature on real `ebaz_gpio_bnn12k` (`19,720` LCC cells).
For an unweighted graph edge e=(u,v), Forman-Ricci curvature is:
  F(e) = 4 - deg(u) - deg(v)
Strongly negative curvature identifies high-stress *bridge edges* connecting
dense communities (prime candidates for replication / spectral placement cuts!).
"""
from __future__ import annotations
import sys
import time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    t0 = time.monotonic()
    info = load_netlist_graph(p)
    A = info["A_lcc"].tocoo()
    deg = np.bincount(A.row, minlength=info["n_lcc"])
    # Unique undirected edges (u < v)
    mask = A.row < A.col
    us, vs = A.row[mask], A.col[mask]
    F = 4 - deg[us] - deg[vs]
    dt = time.monotonic() - t0
    order = np.argsort(F)
    print(f"=== Forman-Ricci Curvature: ebaz_gpio_bnn12k ({len(us):,} edges, {dt:.2f}s) ===")
    print(f"  min={F.min()}  p01={int(np.percentile(F,1))}  median={int(np.median(F))}  max={F.max()}")
    print("  Top-5 most negative bridge edges:")
    for idx in order[:5]:
        print(f"    edge ({us[idx]:5d}, {vs[idx]:5d})  deg=({deg[us[idx]]:2d}, {deg[vs[idx]]:2d})  F(e)={F[idx]}")


if __name__ == "__main__":
    main()
