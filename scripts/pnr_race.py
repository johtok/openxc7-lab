#!/usr/bin/env python3
"""
Parallel multi-seed racing wrapper for nextpnr-xilinx on XC7Z010.
Runs N seeds concurrently (first clean winner takes all, kills the rest!),
and aborts stalled/diverging router2 seeds automatically.
"""
from __future__ import annotations

import argparse
import atexit
import json
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

OVERUSED_RE = re.compile(r"iter=(\d+)\s+wires=\d+\s+overused=(\d+)")
_LIVE_CONTAINERS: set[str] = set()
_CLEANED = False


def _cleanup_all_containers() -> None:
    global _CLEANED
    if _CLEANED:
        return
    _CLEANED = True
    names = list(_LIVE_CONTAINERS)
    _LIVE_CONTAINERS.clear()
    for name in names:
        subprocess.run(
            ["podman", "rm", "-f", name],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def _handle_term(signum: int, _frame) -> None:
    print(f"[pnr_race] Caught signal {signum}; cleaning up {len(_LIVE_CONTAINERS)} containers...", flush=True)
    _cleanup_all_containers()
    raise SystemExit(128 + signum)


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
    _LIVE_CONTAINERS.discard(name)
    subprocess.run(
        ["podman", "rm", "-f", name],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def launch_seed(root: Path, out_dir: Path, seed: int, part: str, xdc: str, extra_args: str = ""):
    sdir = out_dir / f".seed_{seed}"
    if sdir.exists():
        shutil.rmtree(sdir)
    sdir.mkdir(parents=True, exist_ok=True)
    cname = f"pnr-race-{out_dir.name}-s{seed}-{int(time.time())}"
    out_rel = out_dir.relative_to(root).as_posix()
    sdir_rel = sdir.relative_to(root).as_posix()
    sh_cmd = (
        "set -eu; "
        f"part={part}; "
        "db=${PRJXRAY_DB_DIR}/zynq7; "
        f"OUT=/work/{out_rel}; "
        f"SDIR=/work/{sdir_rel}; "
        f'nextpnr-xilinx --seed {seed} --device "$part" {extra_args} '
        f'-o xdc=/work/{xdc} -o fasm="$SDIR/top.fasm" '
        '--report "$SDIR/report.json" --timing-allow-fail '
        '--json "$OUT/top.json" > "$SDIR/nextpnr.log" 2>&1; '
        'fasm2frames --part "$part" --db-root "$db" "$SDIR/top.fasm" > "$SDIR/top.frames"; '
        'xc7frames2bit --part_file "$db/$part/part.yaml" --part_name "$part" '
        '--frm_file "$SDIR/top.frames" --output_file "$SDIR/top.bit"'
    )
    cmd = [
        "podman", "run", "--rm", "--name", cname,
        "--pull=never", "--network=none",
        "--cap-drop=all", "--security-opt=no-new-privileges",
        "-v", f"{root}:/work:rw",
        "localhost/ebaz-openxc7:2026-11-28",
        "sh", "-c", sh_cmd,
    ]
    tag = extra_args.strip() or "default"
    print(f"[pnr_race] LAUNCH seed={seed} [{tag}] ({cname})", flush=True)
    _LIVE_CONTAINERS.add(cname)
    proc = subprocess.Popen(cmd)
    return {"seed": seed, "cname": cname, "sdir": sdir, "proc": proc, "t0": time.monotonic(), "tag": tag}


PORTFOLIO = [
    "",
    "--router2-cong-mult 1.4",
    "--placer-heap-congestion-spread --router2-cong-mult 1.4",
    "--router2-bb-budget --tmg-ripup",
    "--placer-heap-congestion-spread --router2-bb-budget --router2-cong-mult 1.3",
    "--router2-alt-weights --router2-cong-mult 1.4",
    "--router2-slack-order --router2-cong-mult 1.4",
    "--placer-heap-congestion-spread --router2-alt-weights --router2-cong-mult 1.25",
]

PORTFOLIO_NO_SPREAD = [
    "",
    "--router2-cong-mult 1.3",
    "--router2-bb-budget --router2-cong-mult 1.3 --tmg-ripup",
    "--router2-bb-budget --router2-cong-mult 1.25",
    "--router2-alt-weights --router2-cong-mult 1.3",
    "--router2-slack-order --router2-cong-mult 1.3",
    "--router2-alt-weights --router2-bb-budget --router2-cong-mult 1.25",
    "--router2-slack-order --router2-bb-budget --router2-cong-mult 1.25",
]


def count_dsp_in_json(top_json: Path) -> int:
    """Count DSP48E1 recursively across module hierarchy from top."""
    try:
        data = json.loads(top_json.read_text(errors="ignore"))
        modules = data.get("modules", {})
        if not modules:
            return 0
        memo: dict[str, int] = {}

        def count_mod(mname: str) -> int:
            if mname in memo:
                return memo[mname]
            mod = modules.get(mname, {})
            total = 0
            for cell in mod.get("cells", {}).values():
                ct = cell.get("type", "")
                if ct == "DSP48E1":
                    total += 1
                elif ct in modules:
                    total += count_mod(ct)
            memo[mname] = total
            return total

        tops = [n for n, m in modules.items() if m.get("attributes", {}).get("top")]
        if tops:
            return sum(count_mod(t) for t in tops)
        return max(count_mod(n) for n in modules)
    except Exception:
        return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5, 6, 7, 8])
    ap.add_argument("--jobs", type=int, default=4, help="Concurrent nextpnr containers")
    ap.add_argument("--part", default="xc7z010clg400-1")
    ap.add_argument("--xdc", default="hardware/wrapper/ebaz_shell.xdc")
    ap.add_argument("--min-iter", type=int, default=16)
    ap.add_argument("--stall-iters", type=int, default=6)
    ap.add_argument("--max-seed-s", type=float, default=420.0)
    ap.add_argument("--poll-s", type=float, default=5.0)
    ap.add_argument("--portfolio", action="store_true", help="Vary placer/router flags across racing seeds")
    ap.add_argument("--prune-ratio", type=float, default=1.45, help="Abort seeds with overused > ratio * best sibling at same iter")
    ap.add_argument("--prune-min-iter", type=int, default=2, help="Earliest router2 iter to apply sibling pruning")
    ap.add_argument("--dsp-spread-limit", type=int, default=48, help="Auto-disable --placer-heap-congestion-spread above this DSP count")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent.parent
    out_dir = (root / args.out_dir).resolve()
    top_json = out_dir / "top.json"
    if not top_json.exists():
        print(f"Missing {top_json}", file=sys.stderr)
        return 2

    atexit.register(_cleanup_all_containers)
    signal.signal(signal.SIGTERM, _handle_term)
    signal.signal(signal.SIGINT, _handle_term)

    dsp_cnt = count_dsp_in_json(top_json)
    use_no_spread = dsp_cnt > args.dsp_spread_limit
    pool = PORTFOLIO_NO_SPREAD if use_no_spread else PORTFOLIO
    if args.portfolio and use_no_spread:
        print(
            f"[pnr_race] Detected {dsp_cnt} DSP48E1 (> {args.dsp_spread_limit}); "
            "auto-skipping --placer-heap-congestion-spread to avoid macro expansion error.",
            flush=True,
        )

    pending = list(args.seeds)
    active: list[dict] = []
    winner: dict | None = None
    best_by_iter: dict[int, int] = {}

    launch_idx = 0
    try:
        while pending or active:
            while pending and len(active) < args.jobs:
                ea = pool[launch_idx % len(pool)] if args.portfolio else ""
                launch_idx += 1
                active.append(launch_seed(root, out_dir, pending.pop(0), args.part, args.xdc, ea))

            time.sleep(args.poll_s)
            # First pass: collect latest router2 progress across all active siblings
            snapshots: list[tuple[dict, list[tuple[int, int]]]] = []
            for job in active:
                iters = parse_iters(job["sdir"] / "nextpnr.log")
                if iters:
                    it, ov = iters[-1]
                    prev = best_by_iter.get(it)
                    if prev is None or ov < prev:
                        best_by_iter[it] = ov
                snapshots.append((job, iters))

            still: list[dict] = []
            for job, iters in snapshots:
                rc = job["proc"].poll()
                elapsed = time.monotonic() - job["t0"]
                if rc is not None:
                    _LIVE_CONTAINERS.discard(job["cname"])
                    if rc == 0 and winner is None:
                        winner = job
                        print(f"[pnr_race] WINNER seed={job['seed']} [{job['tag']}] in {elapsed:.1f}s!", flush=True)
                        continue
                    print(f"[pnr_race] seed={job['seed']} exited rc={rc} ({elapsed:.1f}s)", flush=True)
                    shutil.rmtree(job["sdir"], ignore_errors=True)
                    continue

                if elapsed > args.max_seed_s:
                    print(f"[pnr_race] ABORT seed={job['seed']}: timeout ({elapsed:.1f}s)", flush=True)
                    kill_container(job["cname"])
                    job["proc"].wait(timeout=15)
                    shutil.rmtree(job["sdir"], ignore_errors=True)
                    continue

                if iters:
                    last_it, last_ov = iters[-1]
                    best_it, best_ov = min(iters, key=lambda x: x[1])
                    # Early sibling pruning: drop clearly dominated seeds at iter >= prune_min_iter
                    sib_best = best_by_iter.get(last_it)
                    if (
                        args.prune_ratio > 1.0
                        and last_it >= args.prune_min_iter
                        and sib_best is not None
                        and sib_best > 0
                        and last_ov > sib_best * args.prune_ratio
                        and len(active) > 1
                    ):
                        print(
                            f"[pnr_race] PRUNE seed={job['seed']}: "
                            f"iter={last_it} ov={last_ov} > {args.prune_ratio:.2f}x sibling_best={sib_best}",
                            flush=True,
                        )
                        kill_container(job["cname"])
                        job["proc"].wait(timeout=15)
                        shutil.rmtree(job["sdir"], ignore_errors=True)
                        continue
                    if last_it >= args.min_iter and (
                        (last_it - best_it >= args.stall_iters and last_ov >= best_ov)
                        or (best_ov > 0 and last_ov > best_ov * 1.25)
                    ):
                        print(
                            f"[pnr_race] ABORT seed={job['seed']}: stalled/diverging "
                            f"(iter={last_it} ov={last_ov} best={best_ov}@{best_it})",
                            flush=True,
                        )
                        kill_container(job["cname"])
                        job["proc"].wait(timeout=15)
                        shutil.rmtree(job["sdir"], ignore_errors=True)
                        continue
                still.append(job)

            if winner is not None:
                for job in still:
                    kill_container(job["cname"])
                    job["proc"].wait(timeout=15)
                    shutil.rmtree(job["sdir"], ignore_errors=True)
                break
            active = still
    except (KeyboardInterrupt, SystemExit):
        _cleanup_all_containers()
        raise
    finally:
        _cleanup_all_containers()

    if winner is None:
        print("[pnr_race] All seeds failed/aborted.", file=sys.stderr)
        return 1

    for fn in ("top.fasm", "top.frames", "top.bit", "report.json", "nextpnr.log"):
        src = winner["sdir"] / fn
        if src.exists():
            shutil.move(str(src), str(out_dir / fn))
    shutil.rmtree(winner["sdir"], ignore_errors=True)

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
        fmax = r.get("fmax", {}).get("fclk0_buf", {}).get("achieved", 0.0)
        print(
            f"[pnr_race] DONE seed={winner['seed']}: "
            f"LUT={u.get('LUT',{}).get('used','?')} "
            f"RAMB18={u.get('RAMB18E1',{}).get('used','?')} "
            f"RAMB36={u.get('RAMB36E1',{}).get('used','?')} "
            f"DSP={u.get('DSP48E1',{}).get('used','?')} "
            f"Fmax={fmax:.2f} MHz",
            flush=True,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
