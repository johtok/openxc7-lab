#!/usr/bin/env python3
"""
Elmore RC Delay Estimator for High-Fanout Nets (Guides `split_fanout.cc`).
Compares single unbuffered fanout-N star net vs balanced k-way cloned tree!
"""
from __future__ import annotations


def elmore_star(fanout: int, r_drv: float = 1.0, c_sink: float = 0.02, r_wire: float = 0.05) -> float:
    return (r_drv + r_wire * fanout * 0.5) * (fanout * c_sink)


def elmore_cloned(fanout: int, copies: int = 4, r_drv: float = 1.0, c_sink: float = 0.02, r_wire: float = 0.05) -> float:
    sub = fanout / copies
    stage1 = (r_drv + r_wire * copies * 0.5) * (copies * c_sink)
    stage2 = (r_drv + r_wire * sub * 0.5) * (sub * c_sink)
    return stage1 + stage2


def main() -> None:
    print("=== Elmore RC High-Fanout Net Delay Model (arbitrary normalized ns) ===")
    for fo in (16, 32, 64, 128, 256):
        d_raw = elmore_star(fo)
        d_cl = elmore_cloned(fo, copies=4)
        print(f"  fanout={fo:3d}  |  unbuffered={d_raw:6.2f}  |  4-way cloned={d_cl:5.2f}  ({d_raw/d_cl:.2f}x faster!)")


if __name__ == "__main__":
    main()
