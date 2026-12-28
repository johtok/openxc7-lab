#!/usr/bin/env python3
"""
Auto-abort multi-seed retry wrapper for nextpnr-xilinx on XC7Z010.
Monitors router2 `overused=` in nextpnr.log and kills stuck/diverging seeds
immediately instead of waiting 20+ minutes on an oscillation.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path

OVERUSED_RE = re.compile(r"iter=(\d+)\s+wires=\d+\s+overused=(\d+)")


def parse_iters(log_path: Path) -> list[tuple[int, int]]:
    if not log_path.exists():
        return []
    out: list[tuple[int, int]] = []
    for line in log_path.read_text(errors="ignore").splitlines():
        m = OVERUSED_RE.search(line)
        if m:
            out.append((int(m.group(1)), int(m.group(2))))
    return out


def kill_container(name: str) -> None:
    subprocess.run(
        ["podman", "rm", "-f", name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def run_seed(
    root: Path,
    out_dir: Path,
    seed: int,
    part: str,
    xdc: str,
    min_iter: int,
    stall_iters: int,
    max_seed_s: float,
    poll_s: float,
) -> bool:
    cname = f"pnr-retry-{out_dir.name}-s{seed}-{int(time.time())}"
    log_path = out_dir / "nextpnr.log"
    if log_path.exists():
        log_path.unlink()

    sh_cmd = (
        "set -eu; "
        f"part={part}; "
        "db=${PRJXRAY_DB_DIR}/zynq7; "
        f"OUT=/work/{out_dir.relative_to(root).as_posix()}; "
        f'nextpnr-xilinx --seed {seed} --device "$part" '
        f'-o xdc=/work/{xdc} -o fasm="$OUT/top.fasm" '
        '--report "$OUT/report.json" --timing-allow-fail '
        '--json "$OUT/top.json" > "$OUT/nextpnr.log" 2>&1; '
        'fasm2frames --part "$part" --db-root "$db" "$OUT/top.fasm" > "$OUT/top.frames"; '
        'xc7frames2bit --part_file "$db/$part/part.yaml" --part_name "$part" '
        '--frm_file "$OUT/top.frames" --output_file "$OUT/top.bit"'
    )

    cmd = [
        "podman", "run", "--rm", "--name", cname,
        "--pull=never", "--network=none",
        "--cap-drop=all", "--security-opt=no-new-privileges",
        "-v", f"{root}:/work:rw",
        "localhost/ebaz-openxc7:2026-11-28",
        "sh", "-c", sh_cmd,
    ]
    print(f"[pnr_retry] Starting seed={seed} ({cname})", flush=True)
    proc = subprocess.Popen(cmd)
    t0 = time.monotonic()

    try:
        while True:
            rc = proc.poll()
            if rc is not None:
                elapsed = time.monotonic() - t0
                if rc == 0:
                    print(f"[pnr_retry] seed={seed} SUCCEEDED in {elapsed:.1f}s", flush=True)
                    return True
                print(f"[pnr_retry] seed={seed} FAILED (rc={rc}) after {elapsed:.1f}s", flush=True)
                return False

            elapsed = time.monotonic() - t0
            if elapsed > max_seed_s:
                print(f"[pnr_retry] ABORT seed={seed}: timeout ({elapsed:.1f}s > {max_seed_s}s)", flush=True)
                kill_container(cname)
                proc.wait(timeout=15)
                return False

            iters = parse_iters(log_path)
            if iters:
                last_it, last_ov = iters[-1]
                best_it, best_ov = min(iters, key=lambda x: x[1])
                if last_it >= min_iter:
                    if last_it - best_it >= stall_iters and last_ov >= best_ov:
                        print(
                            f"[pnr_retry] ABORT seed={seed}: stalled "
                            f"(iter={last_it} overused={last_ov}, best={best_ov} @ iter={best_it})",
                            flush=True,
                        )
                        kill_container(cname)
                        proc.wait(timeout=15)
                        return False
                    if best_ov > 0 and last_ov > best_ov * 1.25:
                        print(
                            f"[pnr_retry] ABORT seed={seed}: diverging "
                            f"(iter={last_it} overused={last_ov} > 1.25x best={best_ov} @ iter={best_it})",
                            flush=True,
                        )
                        kill_container(cname)
                        proc.wait(timeout=15)
                        return False

            time.sleep(poll_s)
    except KeyboardInterrupt:
        kill_container(cname)
        proc.wait(timeout=15)
        raise


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True, help="Relative path under repo root, e.g. artifacts/shells/foo")
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5])
    ap.add_argument("--part", default="xc7z010clg400-1")
    ap.add_argument("--xdc", default="hardware/wrapper/ebaz_shell.xdc")
    ap.add_argument("--min-iter", type=int, default=20)
    ap.add_argument("--stall-iters", type=int, default=8)
    ap.add_argument("--max-seed-s", type=float, default=420.0)
    ap.add_argument("--poll-s", type=float, default=10.0)
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent
    out_dir = (root / args.out_dir).resolve()
    if not (out_dir / "top.json").exists():
        print(f"Missing {out_dir / 'top.json'} (run yosys first)", file=sys.stderr)
        return 2

    for seed in args.seeds:
        if run_seed(root, out_dir, seed, args.part, args.xdc, args.min_iter, args.stall_iters, args.max_seed_s, args.poll_s):
            bit_path = out_dir / "top.bit"
            bin_path = out_dir / "top.bin"
            subprocess.run(
                [sys.executable, str(root / "hardware/fpga_load/bit2bin.py"), "--swap32", str(bit_path), str(bin_path)],
                check=True,
            )
            rpt_path = out_dir / "report.json"
            if rpt_path.exists():
                r = json.loads(rpt_path.read_text())
                u = r.get("utilization", {})
                luts = u.get("SLICE_LUTX", {}).get("used", "?")
                r18 = u.get("RAMB18E1", {}).get("used", "?")
                r36 = u.get("RAMB36E1", {}).get("used", "?")
                dsp = u.get("DSP48E1", {}).get("used", "?")
                fmax = r.get("fmax", {}).get("fclk0_buf", {}).get("achieved", 0.0)
                print(
                    f"[pnr_retry] DONE seed={seed}: LUT={luts} RAMB18={r18} RAMB36={r36} DSP={dsp} Fmax={fmax:.2f} MHz",
                    flush=True,
                )
            return 0

    print("[pnr_retry] All seeds failed or aborted.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
