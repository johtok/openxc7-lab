#!/usr/bin/env python3
"""
KD-Tree Nearest-Free-BEL Legalisation Benchmark at 92.9% Slice Occupancy
(matching ebaz_gpio_bnn12k density on XC7Z010: 17,600 LUT sites!).

Compares linear spiral search over occupied grid vs `scipy.spatial.cKDTree`
nearest-neighbor query on remaining free sites.
"""
from __future__ import annotations
import time
import numpy as np
from scipy.spatial import cKDTree


def main() -> None:
    rng = np.random.default_rng(69)
    W, H = 100, 176  # 17,600 sites matching XC7Z010 LUT count
    occ = rng.random((W, H)) < 0.929  # 92.9% full (bnn12k density!)
    free_pts = np.argwhere(~occ).astype(np.float64)
    n_queries = 400
    queries = rng.uniform([0, 0], [W - 1, H - 1], size=(n_queries, 2))

    # 1. Brute-force Manhattan scan (proxy for linear spiral search in dense regions)
    t0 = time.perf_counter()
    bf_dist = []
    for q in queries:
        d = np.abs(free_pts[:, 0] - q[0]) + np.abs(free_pts[:, 1] - q[1])
        bf_dist.append(float(d.min()))
    t_bf = (time.perf_counter() - t0) * 1000.0

    # 2. cKDTree Manhattan (p=1) index + query
    t1 = time.perf_counter()
    tree = cKDTree(free_pts)
    kd_dist, _ = tree.query(queries, p=1)
    t_kd = (time.perf_counter() - t1) * 1000.0

    assert np.allclose(bf_dist, kd_dist), "KD-tree mismatch!"
    print(f"=== Dense Legalisation Benchmark ({W}x{H} = {W*H:,} sites, 92.9% occupied, {len(free_pts):,} free, {n_queries} queries) ===")
    print(f"  Linear scan (brute-force) : {t_bf:6.2f} ms")
    print(f"  cKDTree (build + query)   : {t_kd:6.2f} ms  ({t_bf/max(1e-6,t_kd):.1f}x faster, exact match!)")


if __name__ == "__main__":
    main()
