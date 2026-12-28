#!/usr/bin/env python3
"""
critical_path_report.py — Logic vs Routing critical-path breakdown across all
routed OpenXC7 Lab shells in artifacts/shells/*/report.json.
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    print("=== Routed Critical-Path Breakdown (nextpnr-xilinx 7077312a, xc7z010clg400-1) ===")
    print(f"{'Shell':26s} {'LUT':>6s} {'FF':>6s} {'DSP':>3s} {'C4':>4s} {'Fmax':>8s} {'Logic':>7s} {'Route':>7s} {'Route%':>7s} {'MaxHop':>7s} {'DSP?':>5s}")
    print("-" * 108)
    for rep_p in sorted((ROOT / "artifacts/shells").glob("*/report.json")):
        name = rep_p.parent.name
        r = json.loads(rep_p.read_text())
        u = r.get("utilization", {})
        lut = u.get("SLICE_LUTX", {}).get("used", 0)
        ff = u.get("SLICE_FFX", {}).get("used", 0)
        dsp = u.get("DSP48E1", {}).get("used", 0)
        c4 = u.get("CARRY4", {}).get("used", 0)
        fmax = next(iter(r.get("fmax", {}).values()), {}).get("achieved", 0.0)
        cp = r.get("critical_paths", [])
        if not cp:
            continue
        steps = cp[0].get("path", [])
        logic_d = sum(s.get("delay", 0.0) for s in steps if s.get("type") == "logic")
        route_d = sum(s.get("delay", 0.0) for s in steps if s.get("type") == "routing")
        max_hop = max((s.get("delay", 0.0) for s in steps if s.get("type") == "routing"), default=0.0)
        tot = logic_d + route_d
        rpct = (route_d / tot * 100.0) if tot > 0 else 0.0
        has_dsp = "yes" if any("dsp" in str(s).lower() for s in steps) else "no"
        print(f"{name:26s} {lut:6d} {ff:6d} {dsp:3d} {c4:4d} {fmax:8.2f} {logic_d:6.2f}ns {route_d:6.2f}ns {rpct:6.1f}% {max_hop:6.2f}ns {has_dsp:>5s}")


if __name__ == "__main__":
    main()
