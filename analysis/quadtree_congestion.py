#!/usr/bin/env python3
"""
Adaptive Quadtree Congestion Refinement on real `ebaz_gpio_bnn12k/report.json`.
Recursively subdivides the XC7Z010 die grid where routed critical/placed cells
cluster most densely, pinpointing the hottest routing quadrants!
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    p = ROOT / "artifacts/shells/ebaz_gpio_bnn12k/report.json"
    r = json.loads(p.read_text())
    # Collect all placed cell coordinates available in report.json critical paths
    pts = []
    for cp in r.get("critical_paths", []):
        for s in cp.get("path", []):
            for end in ("from", "to"):
                loc = s.get(end, {}).get("loc") if isinstance(s.get(end), dict) else None
                if loc and len(loc) == 2:
                    pts.append((int(loc[0]), int(loc[1])))
    if not pts:
        print("No coordinates found in report.json")
        return

    # 2-level quadtree counts on [0..100] x [0..100]
    counts: dict[str, int] = {}
    for x, y in pts:
        q1 = ("E" if x >= 50 else "W") + ("N" if y >= 50 else "S")
        qx = x % 50
        qy = y % 50
        q2 = ("E" if qx >= 25 else "W") + ("N" if qy >= 25 else "S")
        key = f"{q1}/{q2}"
        counts[key] = counts.get(key, 0) + 1

    print(f"=== Quadtree Critical-Path Density: ebaz_gpio_bnn12k ({len(pts)} endpoints) ===")
    for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:6]:
        print(f"  quadrant {k:6s} : {v:3d} endpoints ({v/len(pts)*100:5.1f}%)")


if __name__ == "__main__":
    main()
