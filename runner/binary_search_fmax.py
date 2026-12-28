#!/usr/bin/env python3
"""
Binary-Search Live Silicon FCLK0 Cliff Finder (O(log2 N) SSH probes!).
Assumes the currently loaded EBAZ4205 bitstream uses EMIOGPIO reset=4, start=8,
readback=0xE000A068 and finds the exact highest passing divider in 4 probes!
"""
from __future__ import annotations
import subprocess
import sys


DIVS = [(16, 2), (16, 1), (14, 1), (13, 1), (12, 1), (11, 1), (10, 1), (9, 1), (8, 1), (7, 1), (6, 1)]


def probe(host: str, d0: int, d1: int, golden: int, mask: int) -> bool:
    ctrl = (d1 << 20) | (d0 << 8)
    cmd = (
        f"devmem 0xF8000008 32 0x0000DF0D; devmem 0xF8000170 32 0x{ctrl:08X}; "
        "rb=$(devmem 0xF8000170); "
        "devmem 0xE000A048 32 0x00000004; devmem 0xE000A048 32 0x00000000; "
        "devmem 0xE000A048 32 0x00000008; val=$(devmem 0xE000A068); "
        "echo RB=$rb VAL=$val"
    )
    r = subprocess.run(["ssh", "-o", "ConnectTimeout=5", host, cmd], stdout=subprocess.PIPE, text=True, check=True)
    parts = dict(tok.split("=") for tok in r.stdout.strip().splitlines()[-1].split())
    rb, val = int(parts["RB"], 16), int(parts["VAL"], 16)
    assert rb == ctrl, f"SLCR mismatch: 0x{rb:08X} != 0x{ctrl:08X}"
    mhz = 1600.0 / (d0 * d1)
    ok = (val & mask) == (golden & mask)
    print(f"  probe DIV=({d0:2d},{d1}) FCLK0={mhz:6.2f} MHz -> [{'PASS' if ok else 'FAIL'}] 0x{val:08X}")
    return ok


def main() -> None:
    golden = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0xCF92C040
    host = sys.argv[2] if len(sys.argv) > 2 else "ebaz"
    mask = 0xFFFFFFF0
    lo, hi = 0, len(DIVS) - 1
    best_idx = -1
    probes = 0
    print(f"=== Binary-Search Live Silicon Fmax Finder (golden=0x{golden:08X}, {len(DIVS)} steps) ===")
    try:
        while lo <= hi:
            mid = (lo + hi) // 2
            d0, d1 = DIVS[mid]
            probes += 1
            if probe(host, d0, d1, golden, mask):
                best_idx = mid
                lo = mid + 1
            else:
                hi = mid - 1
    finally:
        subprocess.run(["ssh", "-o", "ConnectTimeout=5", host, "devmem 0xF8000008 32 0x0000DF0D; devmem 0xF8000170 32 0x00400800; devmem 0xF8000004 32 0x0000767B; devmem 0xE000A048 32 0x0"], stdout=subprocess.PIPE)
    d0, d1 = DIVS[best_idx]
    print(f"  FOUND in {probes}/{len(DIVS)} probes: {1600.0/(d0*d1):.2f} MHz (DIV=({d0},{d1}))")


if __name__ == "__main__":
    main()
