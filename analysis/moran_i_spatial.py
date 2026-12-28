#!/usr/bin/env python3
"""
Moran's I Spatial Autocorrelation of Cell Degree on real `ebaz_gpio_bnn12k`
(`19,720` LCC cells). Quantifies whether high-degree routing hotspots cluster
together (I > 0) vs disperse evenly (I ~ 0) across the netlist topology!
"""
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"]
    n = A.shape[0]
    deg = np.asarray(A.sum(axis=1)).ravel()
    z = deg - deg.mean()
    denom = float(np.dot(z, z))
    W_sum = float(A.sum())
    num = float(z @ (A @ z))
    moran_i = (n / W_sum) * (num / denom)
    print(f"=== Moran's I Spatial Autocorrelation: ebaz_gpio_bnn12k ({n:,} cells) ===")
    print(f"  Moran's I = {moran_i:+.4f}  (expected under random = {-1.0/(n-1):+.5f})")
    verdict = "STRONG CLUSTERING (hotspots group together)" if moran_i > 0.2 else (
              "MODERATE CLUSTERING" if moran_i > 0.05 else "NEAR-UNIFORM / DISPERSED")
    print(f"  Verdict   : {verdict}")


if __name__ == "__main__":
    main()
