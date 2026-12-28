#!/usr/bin/env python3
"""
Site-Percolation Threshold Curve on a 100x176 XC7Z010 Manhattan Grid.
Measures giant free-site component fraction as LUT occupancy rises from 30%->95%,
pinpointing the exact percolation phase transition where legalisation explodes!
"""
from __future__ import annotations
import numpy as np
from scipy.ndimage import label


def main() -> None:
    rng = np.random.default_rng(64)
    W, H = 100, 176
    print("=== XC7Z010 Site-Percolation Curve (100x176 = 17,600 LUT sites, 4-neighbor) ===")
    for occ in (0.30, 0.35, 0.40, 0.41, 0.45, 0.50, 0.70, 0.90, 0.929):
        free = rng.random((W, H)) >= occ
        lbl, n_comp = label(free)
        sizes = np.bincount(lbl.ravel())[1:]
        giant = int(sizes.max()) if len(sizes) else 0
        frac = giant / max(1, int(free.sum())) * 100.0
        print(f"  occupancy={occ*100:5.1f}%  free={int(free.sum()):5d}  comps={n_comp:4d}  giant={frac:5.1f}% of free sites")


if __name__ == "__main__":
    main()
