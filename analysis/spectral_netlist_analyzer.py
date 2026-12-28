#!/usr/bin/env python3
"""
Spectral Netlist Analyzer for OpenXC7 Lab (Normalized Hypergraph Laplacian).

Builds a star-expanded sparse adjacency graph from real Yosys/nextpnr `top.json`
netlists (excluding global clock/reset/const nets and fanout > 32) and computes:
  - Algebraic connectivity (lambda_2, Fiedler eigenvalue) via scipy eigsh
  - Fiedler-vector median bisection cut ratio (lower = cleaner floorplan regions)
  - Structural descriptors (carry ratio, DSP ratio, LUT/FF density, high-fanout nets)
  - Automatic bottleneck classification + recommended OpenXC7 compiler recipe

Run:
  uv run --no-project --with numpy --with scipy python3 analysis/spectral_netlist_analyzer.py
"""
from __future__ import annotations
import json
import time
from collections import defaultdict
from pathlib import Path
import numpy as np
from scipy import sparse
from scipy.sparse.linalg import eigsh

ROOT = Path(__file__).resolve().parents[1]


def load_netlist_graph(top_json: Path, max_fanout: int = 32):
    data = json.loads(top_json.read_text())
    # Pick top module (largest cell count)
    mods = data.get("modules", {})
    mname = max(mods, key=lambda k: len(mods[k].get("cells", {})))
    cells = mods[mname].get("cells", {})

    cell_names = list(cells.keys())
    c_idx = {name: i for i, name in enumerate(cell_names)}
    n_cells = len(cell_names)

    # Resource counts
    n_lut = n_ff = n_dsp = n_c4 = 0
    for c in cells.values():
        t = c.get("type", "")
        if t.startswith("LUT"):
            n_lut += 1
        elif t.startswith("FD"):
            n_ff += 1
        elif t == "DSP48E1":
            n_dsp += 1
        elif t == "CARRY4":
            n_c4 += 1

    # Net -> incident cell indices
    nets: dict[int, list[int]] = defaultdict(list)
    for cname, c in cells.items():
        ci = c_idx[cname]
        for bits in c.get("connections", {}).values():
            for b in bits:
                if isinstance(b, int):
                    nets[b].append(ci)

    # Filter out global nets (fanout > max_fanout) and trivial nets (< 2 cells)
    n_hi_fo = 0
    rows, cols, vals = [], [], []
    local_nets = []
    for members in nets.values():
        uniq = list(set(members))
        k = len(uniq)
        if k < 2:
            continue
        if k > max_fanout:
            n_hi_fo += 1
            continue
        local_nets.append(uniq)
        # Clique expansion with 1/(k-1) weight (standard hypergraph Laplacian)
        w = 1.0 / (k - 1)
        for i in range(k):
            ui = uniq[i]
            for j in range(i + 1, k):
                uj = uniq[j]
                rows.append(ui); cols.append(uj); vals.append(w)
                rows.append(uj); cols.append(ui); vals.append(w)

    A = sparse.coo_matrix((vals, (rows, cols)), shape=(n_cells, n_cells)).tocsr()
    # Keep only the largest connected component for well-posed lambda_2
    n_comp, labels = sparse.csgraph.connected_components(A, directed=False)
    comp_sizes = np.bincount(labels)
    lcc = int(np.argmax(comp_sizes))
    mask = labels == lcc
    idx_map = np.full(n_cells, -1, dtype=np.int32)
    lcc_indices = np.where(mask)[0]
    idx_map[lcc_indices] = np.arange(len(lcc_indices))
    A_lcc = A[lcc_indices][:, lcc_indices]

    return {
        "module": mname,
        "n_cells": n_cells,
        "n_lcc": len(lcc_indices),
        "n_comp": n_comp,
        "n_nets": len(local_nets),
        "n_hi_fo": n_hi_fo,
        "n_lut": n_lut,
        "n_ff": n_ff,
        "n_dsp": n_dsp,
        "n_c4": n_c4,
        "A_lcc": A_lcc,
        "local_nets": local_nets,
        "idx_map": idx_map,
    }


def spectral_metrics(info: dict) -> dict:
    A = info["A_lcc"]
    n = A.shape[0]
    deg = np.asarray(A.sum(axis=1)).ravel()
    inv_sqrt = np.where(deg > 0, 1.0 / np.sqrt(deg), 0.0)
    D_inv = sparse.diags(inv_sqrt)
    # Normalized Laplacian L_sym = I - D^-1/2 A D^-1/2
    L = sparse.eye(n, format="csr") - D_inv @ A @ D_inv

    # Compute 2 smallest eigenvalues/vectors (lambda_1 ~ 0, lambda_2 = Fiedler)
    evals, evecs = eigsh(L, k=2, which="SM", tol=1e-3, maxiter=2000)
    order = np.argsort(evals)
    lam2 = float(max(0.0, evals[order[1]]))
    fiedler = evecs[:, order[1]]

    # Median bisection cut ratio on LCC local hyperedges
    med = float(np.median(fiedler))
    side = fiedler >= med
    idx_map = info["idx_map"]
    cut = 0
    total = 0
    for net in info["local_nets"]:
        mapped = [idx_map[u] for u in net if idx_map[u] >= 0]
        if len(mapped) < 2:
            continue
        total += 1
        s0 = side[mapped[0]]
        if any(side[m] != s0 for m in mapped[1:]):
            cut += 1
    cut_ratio = cut / total if total else 0.0

    # Simple spectral + structural recipe classifier
    c4_ratio = info["n_c4"] / max(1, info["n_lut"])
    if info["n_dsp"] >= 20 and info["n_lut"] < 3000:
        cls, recipe = "DSP-BOUND", "xilinx_dsp_pack + pack_dsp_mreg_pipe (check MREG=1)"
    elif info["n_lut"] >= 12000 and c4_ratio < 0.05:
        cls, recipe = "CONGESTION-BOUND", "bit-sliced pop6_lut6 + nextpnr --threads 16 --parallel-refine --router2-bb-budget"
    elif c4_ratio >= 0.08:
        cls, recipe = "CARRY-BOUND", "pack_cmp_lut6 + pack_csa_lut6 + spectral bisection floorplan"
    elif lam2 < 0.02 and cut_ratio < 0.05:
        cls, recipe = "MODULAR/HIERARCHICAL", "recursive spectral bisection -> disjoint core regions"
    else:
        cls, recipe = "BALANCED", "xilinx_dsp_pack -factor -offset-bcast + default nextpnr 16t"

    return {
        "lam2": lam2,
        "cut_ratio": cut_ratio,
        "c4_ratio": c4_ratio,
        "class": cls,
        "recipe": recipe,
    }


def main():
    targets = [
        "ebaz_gpio_u1_400mac",
        "ebaz_gpio_u2_240mac",
        "ebaz_gpio_qnn_4x",
        "ebaz_gpio_qnn_10x",
        "ebaz_gpio_bnn12k",
    ]
    print("=== Spectral Netlist Analysis (Normalized Hypergraph Laplacian, real top.json) ===")
    print(f"{'Design':22s} {'Module':22s} {'Cells':>6s} {'LCC':>6s} {'DSP':>3s} {'C4':>4s} {'HiFO':>4s} {'lambda_2':>9s} {'Cut%':>6s}  Class")
    print("-" * 116)
    for name in targets:
        p = ROOT / "artifacts/shells" / name / "top.json"
        if not p.exists():
            continue
        t0 = time.monotonic()
        info = load_netlist_graph(p)
        m = spectral_metrics(info)
        dt = time.monotonic() - t0
        print(f"{name:22s} {info['module']:22s} {info['n_cells']:6d} {info['n_lcc']:6d} "
              f"{info['n_dsp']:3d} {info['n_c4']:4d} {info['n_hi_fo']:4d} "
              f"{m['lam2']:9.5f} {m['cut_ratio']*100:5.1f}%  {m['class']} ({dt:.2f}s)")
        print(f"   -> recommended: {m['recipe']}")


if __name__ == "__main__":
    main()
