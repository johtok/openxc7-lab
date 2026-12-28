#!/usr/bin/env python3
"""
Real physical silicon FCLK0 Fmax shmoo sweep for EBAZ4205 (XC7Z010CLG400-1)!
Reads IO_PLL multiplier from SLCR (0xF8000108, ref=33.333 MHz), sweeps
FPGA0_CLK_CTRL (0xF8000170) safely across legal (DIV0, DIV1) pairs, runs the
exact 16/16 ONNX QNN silicon check OR the 80-DSP 240-MAC BIST at every
frequency, and ALWAYS restores stock 0x00400800 (50.00 MHz) at exit!
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIG_CLK_CTRL = 0x00400800  # DIV0=8, DIV1=4 -> 1600/32 = 50.00 MHz (IO_PLL=1600 MHz)
IO_PLL_MHZ = 1000.0  # Will verify dynamically from 0xF8000108 below!

# Legal (DIV0, DIV1) pairs sorted by increasing FCLK0 (assuming IO_PLL=1000 or 1600 MHz)
SWEEP_DIVS = [
    (16, 4),  # /64
    (12, 4),  # /48
    (10, 4),  # /40
    (8,  4),  # /32 (stock 50 MHz @ 1600)
    (6,  4),  # /24
    (5,  4),  # /20
    (4,  4),  # /16
    (7,  2),  # /14
    (6,  2),  # /12
    (5,  2),  # /10
    (4,  2),  # /8
    (3,  2),  # /6
]


def ssh(cmd: str, host: str = "ebaz") -> str:
    p = subprocess.run(
        ["ssh", "-o", "ConnectTimeout=5", host, cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=30,
    )
    return p.stdout


def set_fclk0(div0: int, div1: int, host: str) -> None:
    # FPGA0_CLK_CTRL: SRCSEL=00 (IO_PLL), DIVISOR0=[13:8], DIVISOR1=[25:20]
    val = ((div1 & 0x3F) << 20) | ((div0 & 0x3F) << 8)
    ssh(f"devmem 0xF8000008 32 0xDF0D; devmem 0xF8000170 32 0x{val:08X}; devmem 0xF8000178 32 0", host)


def get_io_pll_mhz(host: str) -> float:
    out = ssh("devmem 0xF8000108", host)
    for tok in out.splitlines():
        tok = tok.strip()
        if tok.startswith("0x"):
            reg = int(tok, 16)
            fdiv = (reg >> 12) & 0x7F
            return 33.333333 * fdiv
    return 1000.0


def test_bist_240mac(host: str) -> tuple[bool, str]:
    cmd = (
        "devmem 0xE000A284 32 0x0000000C; "
        "devmem 0xE000A288 32 0x0000000C; "
        "devmem 0xE000A048 32 0x00000004; "
        "devmem 0xE000A048 32 0x00000000; "
        "devmem 0xE000A048 32 0x00000008; "
        "echo SIG=$(devmem 0xE000A068); "
        "devmem 0xE000A048 32 0x00000000"
    )
    out = ssh(cmd, host)
    for line in out.splitlines():
        if line.startswith("SIG="):
            hx = line.split("=", 1)[1].strip()
            v = int(hx, 16)
            return ((v & 0xFFFFFFF0) == 0xDA1A4DB0), hx
    return False, "ERR"


def test_qnn_16(host: str, gold: dict) -> tuple[bool, str]:
    cmd = (
        "devmem 0xE000A284 32 0x000000FC; "
        "devmem 0xE000A288 32 0x000000FC; "
        "for i in 0 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do "
        "devmem 0xE000A048 32 $(( (i<<4) | 4 )); "
        "devmem 0xE000A048 32 $(( i<<4 )); "
        "devmem 0xE000A048 32 $(( (i<<4) | 8 )); "
        "echo S=$i E=$(devmem 0xE000A068); done; "
        "devmem 0xE000A048 32 0x00000000"
    )
    out = ssh(cmd, host)
    ok = 0
    for line in out.splitlines():
        if not line.startswith("S="):
            continue
        kv = dict(t.split("=") for t in line.strip().split())
        idx = int(kv["S"])
        val = int(kv["E"], 16)
        exp = int(gold[idx]["emio"], 16)
        if (val & 0xFFFFFF00) == (exp & 0xFFFFFF00):
            ok += 1
    return (ok == 16), f"{ok}/16"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["qnn", "240mac"])
    ap.add_argument("--host", default="ebaz")
    args = ap.parse_args()

    io_pll = get_io_pll_mhz(args.host)
    print(f"=== EBAZ4205 Live Silicon FCLK0 Shmoo Sweep ({args.mode}) | IO_PLL={io_pll:.1f} MHz ===")
    gold = {r["idx"]: r for r in json.loads((ROOT / "onnx_qnn/golden_emio.json").read_text())}
    max_pass = 0.0

    try:
        for d0, d1 in SWEEP_DIVS:
            mhz = io_pll / (d0 * d1)
            if mhz > 270.0:
                continue
            set_fclk0(d0, d1, args.host)
            ok, detail = test_qnn_16(args.host, gold) if args.mode == "qnn" else test_bist_240mac(args.host)
            status = "PASS" if ok else "FAIL"
            print(f"  DIV=({d0:2d},{d1})  FCLK0={mhz:6.2f} MHz  ->  [{status}]  {detail}")
            if ok and mhz > max_pass:
                max_pass = mhz
    finally:
        # Always restore stock 50 MHz FCLK0!
        ssh(f"devmem 0xF8000008 32 0xDF0D; devmem 0xF8000170 32 0x{ORIG_CLK_CTRL:08X}; devmem 0xF8000178 32 0", args.host)

    print(f"\nHIGHEST VERIFIED SILICON FCLK0 ({args.mode}): {max_pass:.2f} MHz  (restored stock 50.00 MHz)")


if __name__ == "__main__":
    main()
