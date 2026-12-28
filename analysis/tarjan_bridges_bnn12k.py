#!/usr/bin/env python3
"""
Iterative Tarjan Bridge Detection (2-Edge-Connected Components) on `ebaz_gpio_bnn12k`.
Finds exact single-wire routing bridges whose removal disconnects the netlist graph!
"""
from __future__ import annotations
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "analysis"))
from spectral_netlist_analyzer import load_netlist_graph


def find_bridges(n: int, adj: list[list[int]]) -> list[tuple[int, int]]:
    disc = [-1] * n
    low = [0] * n
    parent = [-1] * n
    bridges: list[tuple[int, int]] = []
    timer = 0
    for root in range(n):
        if disc[root] != -1:
            continue
        disc[root] = low[root] = timer
        timer += 1
        stk = [(root, 0)]
        while stk:
            u, ei = stk[-1]
            if ei < len(adj[u]):
                stk[-1] = (u, ei + 1)
                v = adj[u][ei]
                if disc[v] == -1:
                    parent[v] = u
                    disc[v] = low[v] = timer
                    timer += 1
                    stk.append((v, 0))
                elif v != parent[u]:
                    if disc[v] < low[u]:
                        low[u] = disc[v]
            else:
                stk.pop()
                p = parent[u]
                if p != -1:
                    if low[u] < low[p]:
                        low[p] = low[u]
                    if low[u] > disc[p]:
                        bridges.append((p, u))
    return bridges


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/top.json"
    info = load_netlist_graph(p)
    A = info["A_lcc"].tocsr()
    n = info["n_lcc"]
    adj = [A.indices[A.indptr[i]:A.indptr[i + 1]].tolist() for i in range(n)]
    t0 = time.monotonic()
    bridges = find_bridges(n, adj)
    dt = time.monotonic() - t0
    print(f"=== Tarjan Bridges: ebaz_gpio_bnn12k ({n:,} LCC cells, {dt:.2f}s) ===")
    print(f"  Single-wire bridges found: {len(bridges):,}  (sample: {bridges[:5]})")


if __name__ == "__main__":
    main()
