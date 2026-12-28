#!/usr/bin/env python3
"""
Direct Hypergraph Normalized Laplacian (Zhou-Huang-Scholkopf) on real
`ebaz_gpio_bnn12k` (`19,720` LCC cells) — NO clique-expansion bias!
  L_h = I - D_v^{-1/2} H D_e^{-1} H^T D_v^{-1/2}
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


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    data = json.loads(p.read_text())
    mods = data["modules"]
    mname = max(mods, key=lambda k: len(mods[k].get("cells", {})))
    cells = mods[mname]["cells"]
    c_idx = {k: i for i, k in enumerate(cells)}
    n_v = len(cells)

    nets: dict[int, list[int]] = defaultdict(list)
    for cname, c in cells.items():
        ci = c_idx[cname]
        for bits in c.get("connections", {}).values():
            for b in bits:
                if isinstance(b, int):
                    nets[b].append(ci)

    # Keep local hyperedges (2 <= fanout <= 32)
    rows, cols, vals = [], [], []
    e_id = 0
    for mem in nets.values():
        u = list(set(mem))
        if 2 <= len(u) <= 32:
            for v in u:
                rows.append(v); cols.append(e_id); vals.append(1.0)
            e_id += 1

    H = sparse.coo_matrix((vals, (rows, cols)), shape=(n_v, e_id)).tocsr()
    dv = np.asarray(H.sum(axis=1)).ravel()
    de = np.asarray(H.sum(axis=0)).ravel()
    # Keep non-isolated vertices
    active = dv > 0
    H = H[active, :]
    dv = dv[active]
    n_act = H.shape[0]
    t0 = time.monotonic()
    Dv_inv = sparse.diags(1.0 / np.sqrt(dv))
    De_inv = sparse.diags(1.0 / de)
    # Implicit operator: apply L_h = I - Dv^{-1/2} H De^{-1} H^T Dv^{-1/2} without materializing!
    from scipy.sparse.linalg import LinearOperator
    def matvec(x):
        y = Dv_inv @ x
        y = H.T @ y
        y = De_inv @ y
        y = H @ y
        y = Dv_inv @ y
        return x - y
    op = LinearOperator((n_act, n_act), matvec=matvec, dtype=np.float64)
    ev = eigsh(op, k=4, which="SM", tol=1e-2, maxiter=2000, return_eigenvectors=False)
    ev = np.sort(ev)
    dt = time.monotonic() - t0
    print(f"=== Zhou Direct Hypergraph Laplacian: ebaz_gpio_bnn12k ({n_act:,} cells, {e_id:,} hyperedges, {dt:.2f}s) ===")
    print(f"  Smallest 4 eigenvalues: {[round(float(max(0.0, e)), 6) for e in ev]}")


if __name__ == "__main__":
    main()
