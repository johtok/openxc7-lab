#!/usr/bin/env python3
"""
Multi-core parallel nextpnr-xilinx sweep runner for OpenXC7 Lab.
Eliminates the single-threaded wall-clock bottleneck by dispatching independent
seeds concurrently across host CPU cores (each inside rootless Podman).
"""
import argparse
import concurrent.futures
import json
import os
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_seed(args: tuple[str, str, int, str, bool]) -> dict:
    netlist_rel, xdc_rel, seed, out_dir_rel, fast_flags = args
    rep_rel = f"{out_dir_rel}/rep_s{seed}.json"
    extra = "--placer-heap-alpha 0.2" if fast_flags else ""
    cmd = (
        f"nextpnr-xilinx --device xc7z010clg400-1 "
        f"--json /work/{netlist_rel} -o xdc=/work/{xdc_rel} "
        f"--freq 100 --seed {seed} --timing-allow-fail "
        f"--report /work/{rep_rel} {extra}"
    )
    t0 = time.monotonic()
    p = subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:rw",
         "localhost/ebaz-openxc7:2026-11-28", "sh", "-c", cmd],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=300,
    )
    dt = time.monotonic() - t0
    fmax = 0.0
    if p.returncode == 0 and (ROOT / rep_rel).exists():
        r = json.loads((ROOT / rep_rel).read_text())
        fmax = float(next(iter(r.get("fmax", {}).values()), {}).get("achieved", 0.0))
    return {"seed": seed, "rc": p.returncode, "time_s": round(dt, 2), "fmax": round(fmax, 2)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("netlist_rel", help="Repo-relative synthesized JSON netlist")
    ap.add_argument("--xdc", default="benchmarks/micro/ooc_harness.xdc")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--fast", action="store_true")
    args = ap.parse_args()

    out_rel = "artifacts/parallel_sweep"
    (ROOT / out_rel).mkdir(parents=True, exist_ok=True)
    tasks = [(args.netlist_rel, args.xdc, s, out_rel, args.fast) for s in range(1, args.seeds + 1)]

    print(f"=== Parallel Sweep: {args.seeds} seeds on {args.jobs} workers ({args.netlist_rel}) ===")
    t0 = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        results = list(ex.map(run_seed, tasks))
    wall = time.monotonic() - t0
    serial_est = sum(r["time_s"] for r in results)
    for r in sorted(results, key=lambda x: x["seed"]):
        print(f"  seed {r['seed']}: rc={r['rc']}  Fmax={r['fmax']:6.2f} MHz  ({r['time_s']:5.1f}s)")
    best = max(results, key=lambda x: x["fmax"])
    print(f"\nWall-clock: {wall:.2f}s  |  Serial sum: {serial_est:.2f}s  |  Effective speedup: {serial_est / max(wall, 0.1):.2f}x")
    print(f"Best seed:  #{best['seed']} ({best['fmax']:.2f} MHz)")


if __name__ == "__main__":
    main()
