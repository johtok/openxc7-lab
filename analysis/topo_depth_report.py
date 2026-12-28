#!/usr/bin/env python3
"""
Topological Levelization Combinational Depth Histogram on real `top.json` netlists.
Computes exact FF-to-FF combinational depth (O(V+E)) without running nextpnr-xilinx!
"""
from __future__ import annotations
import json
from collections import Counter, defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def analyze(path: Path) -> None:
    data = json.loads(path.read_text())
    mods = data["modules"]
    mname = max(mods, key=lambda k: len(mods[k].get("cells", {})))
    cells = mods[mname]["cells"]

    drivers: dict[int, str] = {}
    readers: dict[int, list[str]] = defaultdict(list)
    comb = set()
    for cname, c in cells.items():
        t = c.get("type", "")
        is_seq = t.startswith("FD") or t == "DSP48E1"
        if not is_seq and (t.startswith("LUT") or t in ("CARRY4", "MUXF7", "MUXF8")):
            comb.add(cname)
        pdirs = c.get("port_directions", {})
        for pname, bits in c.get("connections", {}).items():
            d = pdirs.get(pname, "")
            for b in bits:
                if not isinstance(b, int):
                    continue
                if d == "output":
                    drivers[b] = cname
                elif d == "input":
                    readers[b].append(cname)

    indeg = {u: 0 for u in comb}
    adj: dict[str, list[str]] = defaultdict(list)
    for b, drv in drivers.items():
        if drv not in comb:
            continue
        for r in readers.get(b, []):
            if r in comb and r != drv:
                adj[drv].append(r)
                indeg[r] += 1

    depth = {u: 1 for u in comb}
    q = deque(u for u, d in indeg.items() if d == 0)
    visited = 0
    while q:
        u = q.popleft()
        visited += 1
        for v in adj.get(u, []):
            if depth[u] + 1 > depth[v]:
                depth[v] = depth[u] + 1
            indeg[v] -= 1
            if indeg[v] == 0:
                q.append(v)
    max_d = max(depth.values()) if depth else 0
    hist = Counter(depth.values())
    top_d = sorted(hist.items())[-3:]
    print(f"  {path.parent.name:22s} ({mname:24s})  comb_cells={len(comb):5d}  max_depth={max_d:2d}  top_levels={top_d}")


def main() -> None:
    print("=== Topological Combinational Depth (O(V+E) Pre-P&R, real top.json) ===")
    for name in ("ebaz_gpio_kws", "ebaz_gpio_u1_400mac", "ebaz_gpio_u2_240mac", "ebaz_gpio_qnn_10x", "ebaz_gpio_bnn12k"):
        p = ROOT / "artifacts/shells" / name / "top.json"
        if p.exists():
            analyze(p)


if __name__ == "__main__":
    main()
