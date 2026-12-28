#!/usr/bin/env python3
"""
One-command BFP8 MLP -> Live EBAZ4205 (0xEBA200B7) auto-pipeline.

Takes a compiled .npz spec (from any PyTorch 3-layer MLP / CNN-stem / pyramid),
compiles it to .ebfp8d64 (sign-magnitude BFP8), reports z8 sparsity & BRAM fit,
uploads to `ssh ebaz`, runs live @ requested FCLK0 (default 145.45 MHz),
restores 50.00 MHz safely, and prints the verified accuracy + b=1..128 report.
"""
import argparse
import subprocess
import sys
import time
from pathlib import Path
import numpy as np

CLOCK_REGS = {
    "50.00": "0x00400800",
    "80.00": "0x00101400",
    "100.00": "0x00101000",
    "114.29": "0x00100E00",
    "123.08": "0x00100D00",
    "133.33": "0x00100C00",
    "145.45": "0x00100B00",
    "160.00": "0x00100A00",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spec", required=True, help="Path to BFP8 .npz model spec")
    ap.add_argument("--host", default="ebaz")
    ap.add_argument("--runner", default="/tmp/bfp8_dsp32_sm_v4_runner")
    ap.add_argument("--mhz", default="145.45", choices=sorted(CLOCK_REGS.keys()))
    ap.add_argument("--skip-hw", action="store_true", help="Compile & check fit only")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent
    spec = Path(args.spec).resolve()
    d = np.load(spec)
    qW1, qW2, qW3 = d["qW1"], d["qW2"], d["qW3"]
    qX = d["qX_te"]
    K0, H1 = qW1.shape
    _, H2 = qW2.shape
    _, O = qW3.shape
    n_slots = (H1 // 8) * (K0 // 8) + (H2 // 8) * (H1 // 8) + 2 * (H2 // 8)
    z8 = (qX.reshape(qX.shape[0], K0 // 8, 8) == 0).all(axis=2).mean()
    print(f"[autopipe] Model: {spec.name} | shape={K0}->{H1}->{H2}->{O} | slots={n_slots}/2048 ({100*n_slots/2048:.1f}%) | z8={z8*100:.1f}%")
    if n_slots > 2048:
        print(f"[autopipe] ERROR: exceeds 128 KiB BRAM (2048 slots)!", file=sys.stderr)
        return 1

    out_bin = Path(f"/tmp/{spec.stem}.ebfp8d64")
    t0 = time.perf_counter()
    subprocess.run(
        [sys.executable, str(root / "compiler/ebaz_bfp8_dsp64_b2_compile.py"), "--spec", str(spec), "--out", str(out_bin)],
        check=True,
    )
    print(f"[autopipe] Compiled in {(time.perf_counter()-t0)*1000:.2f} ms -> {out_bin}")

    if args.skip_hw:
        return 0

    subprocess.run(["scp", "-q", str(out_bin), f"{args.host}:/tmp/{out_bin.name}"], check=True)
    reg = CLOCK_REGS[args.mhz]
    remote = (
        f"devmem 0xF8000008 32 0xDF0D; "
        f"devmem 0xF8000170 32 {reg}; "
        f"{args.runner} /tmp/{out_bin.name}; "
        f"devmem 0xF8000170 32 0x00400800"
    )
    print(f"[autopipe] Running live on {args.host} @ {args.mhz} MHz ({reg})...")
    r = subprocess.run(["ssh", args.host, remote], capture_output=True, text=True)
    for line in r.stdout.splitlines():
        if line.strip():
            print("  " + line)
    if r.returncode != 0:
        print(r.stderr, file=sys.stderr)
        return r.returncode
    print("[autopipe] OK — board restored to 50.00 MHz (0x00400800).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
