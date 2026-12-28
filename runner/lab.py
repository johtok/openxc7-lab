#!/usr/bin/env python3
"""Minimal reproducible OpenXC7 benchmark orchestrator."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_DIR = ROOT / "benchmarks" / "manifests"
ARTIFACTS_DIR = ROOT / "artifacts"
RESULTS_DIR = ROOT / "results"
LOGS_DIR = RESULTS_DIR / "logs"
DB_PATH = RESULTS_DIR / "runs.sqlite"
JSONL_PATH = RESULTS_DIR / "runs.jsonl"

OPENXC7_IMAGE = os.environ.get("OPENXC7_IMAGE", "localhost/ebaz-openxc7:2026-11-28")
DEFAULT_PART = "xc7z010clg400-1"

FLOWS = {
    "default": {
        "synth_args": "-arch xc7",
        "nextpnr_args": [],
        "description": "Default Yosys synth_xilinx + default nextpnr-xilinx",
    },
    "abc9": {
        "synth_args": "-arch xc7 -abc9",
        "nextpnr_args": [],
        "description": "Yosys synth_xilinx -abc9 + default nextpnr-xilinx",
    },
    "flatten_abc9": {
        "synth_args": "-arch xc7 -flatten -abc9",
        "nextpnr_args": [],
        "description": "Yosys synth_xilinx -flatten -abc9 + default nextpnr-xilinx",
    },
}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_manifests() -> list[dict]:
    items = []
    for p in sorted(MANIFEST_DIR.glob("*.json")):
        data = json.loads(p.read_text())
        data["_manifest_path"] = str(p.relative_to(ROOT))
        items.append(data)
    return items


def find_manifest(bench_id: str) -> dict:
    for m in load_manifests():
        if m["id"] == bench_id:
            return m
    raise SystemExit(f"Unknown benchmark id: {bench_id}")


def init_db() -> sqlite3.Connection:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    ARTIFACTS_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            timestamp TEXT,
            benchmark TEXT,
            family TEXT,
            category TEXT,
            part TEXT,
            flow TEXT,
            seed INTEGER,
            target_clock_mhz REAL,
            status TEXT,
            timing_pass INTEGER,
            synth_cached INTEGER,
            synth_seconds REAL,
            pnr_seconds REAL,
            total_seconds REAL,
            lut_used INTEGER,
            lut_avail INTEGER,
            ff_used INTEGER,
            ff_avail INTEGER,
            dsp_used INTEGER,
            dsp_avail INTEGER,
            bram36_used INTEGER,
            carry4_used INTEGER,
            fmax_mhz REAL,
            setup_slack_ns REAL,
            source_hash TEXT,
            netlist_hash TEXT,
            yosys_version TEXT,
            nextpnr_version TEXT,
            log_dir TEXT,
            raw_json TEXT
        )
        """
    )
    conn.commit()
    return conn


def run_podman(cmd: str, timeout: int = 300) -> tuple[int, str, float]:
    full = [
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "--cap-drop=all", "--security-opt=no-new-privileges",
        "-v", f"{ROOT}:/work:rw",
        OPENXC7_IMAGE,
        "sh", "-c", cmd,
    ]
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            full, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, timeout=timeout,
        )
        elapsed = time.monotonic() - t0
        return proc.returncode, proc.stdout, elapsed
    except subprocess.TimeoutExpired as exc:
        elapsed = time.monotonic() - t0
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        return 124, out + "\n[TIMEOUT]\n", elapsed


def get_tool_versions() -> tuple[str, str]:
    rc, out, _ = run_podman("yosys -V; nextpnr-xilinx --version 2>&1 | head -n 1", timeout=30)
    lines = [ln.strip() for ln in out.splitlines() if ln.strip()]
    yosys_v = lines[0] if lines else "unknown"
    nextpnr_v = lines[1] if len(lines) > 1 else "unknown"
    return yosys_v, nextpnr_v


def parse_util(report: dict, key: str) -> tuple[int | None, int | None]:
    util = report.get("utilization", {})
    entry = util.get(key)
    if not isinstance(entry, dict):
        return None, None
    return entry.get("used"), entry.get("available")


def parse_fmax(report: dict, clk_name: str) -> tuple[float | None, float | None]:
    fmax_map = report.get("fmax", {})
    if not isinstance(fmax_map, dict) or not fmax_map:
        return None, None
    # Match exact clock name, suffix, or first entry
    entry = fmax_map.get(clk_name)
    if entry is None:
        for k, v in fmax_map.items():
            if clk_name in k:
                entry = v
                break
    if entry is None:
        entry = next(iter(fmax_map.values()))
    if not isinstance(entry, dict):
        return None, None
    achieved = entry.get("achieved")
    constraint = entry.get("constraint")
    slack = None
    if achieved and constraint and achieved > 0 and constraint > 0:
        slack = (1000.0 / constraint) - (1000.0 / achieved)
    return achieved, slack


def sum_util(report: dict, keys: list[str]) -> tuple[int, int | None]:
    used_total = 0
    avail_total = None
    util = report.get("utilization", {})
    for k in keys:
        if k in util and isinstance(util[k], dict):
            used_total += int(util[k].get("used", 0))
            if util[k].get("available") is not None:
                avail_total = (avail_total or 0) + int(util[k]["available"])
    return used_total, avail_total


def cmd_doctor(_args: argparse.Namespace) -> int:
    print(f"repo: {ROOT}")
    print(f"image: {OPENXC7_IMAGE}")
    rc, out, dt = run_podman("yosys -V; nextpnr-xilinx --version 2>&1 | head -n 1; test -f /opt/openxc7/share/nextpnr/himbaechel/xilinx/chipdb-xc7z010.bin && echo chipdb-xc7z010=OK", timeout=30)
    print(out.strip())
    print(f"container_check_s: {dt:.2f} (rc={rc})")
    df = subprocess.run(["df", "-h", str(ROOT)], stdout=subprocess.PIPE, text=True).stdout.strip().splitlines()[-1]
    print(f"disk: {df}")
    return rc


def cmd_hw_status(_args: argparse.Namespace) -> int:
    cmd = (
        "uname -sr; cat /sys/class/fpga_manager/fpga0/state 2>/dev/null || echo unknown; "
        "ip -br addr show eth0; printf 'carrier='; cat /sys/class/net/eth0/carrier"
    )
    proc = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "ebaz", cmd], text=True)
    return proc.returncode


def cmd_bench_list(_args: argparse.Namespace) -> int:
    for m in load_manifests():
        print(f"{m['id']:20s}  {m['category']:8s}  {m['family']:14s}  top={m['top']}  clk={m['constraints']['target_clock_mhz']}MHz  split={m.get('split','dev')}")
    return 0


def parse_yosys_stat(stat_path: Path) -> dict[str, int]:
    data = json.loads(stat_path.read_text())
    design = data.get("design", {})
    cells = design.get("num_cells_by_type", {})
    luts = sum(int(v) for k, v in cells.items() if k.startswith("LUT"))
    ffs = sum(int(v) for k, v in cells.items() if k in {"FDRE", "FDSE", "FDCE", "FDPE", "FD"})
    dsp = int(cells.get("DSP48E1", 0))
    bram36 = int(cells.get("RAMB36E1", 0))
    bram18 = int(cells.get("RAMB18E1", 0))
    c4 = int(cells.get("CARRY4", 0))
    return {
        "lut_used": luts,
        "ff_used": ffs,
        "dsp_used": dsp,
        "bram36_used": bram36 + (bram18 + 1) // 2,
        "carry4_used": c4,
    }


def run_single(manifest: dict, flow_name: str, seed: int, conn: sqlite3.Connection, yosys_v: str, nextpnr_v: str) -> dict:
    if flow_name not in FLOWS:
        raise SystemExit(f"Unknown flow: {flow_name}")
    flow = FLOWS[flow_name]
    bench_id = manifest["id"]
    top = manifest["top"]
    part = manifest.get("target", {}).get("part", DEFAULT_PART)
    clk_port = manifest.get("constraints", {}).get("clock_port", "clk")
    target_mhz = float(manifest.get("constraints", {}).get("target_clock_mhz", 100))
    synth_only = manifest.get("capability") == "synth_only"

    src_files = [ROOT / f for f in manifest["files"]]
    src_hasher = hashlib.sha256()
    for sf in src_files:
        src_hasher.update(str(sf.relative_to(ROOT)).encode())
        src_hasher.update(sha256_file(sf).encode())
    source_hash = src_hasher.hexdigest()[:16]

    noiopad = " -noiopad" if synth_only else ""
    synth_key = hashlib.sha256(
        f"{bench_id}|{source_hash}|{flow_name}|{flow['synth_args']}{noiopad}|{yosys_v}".encode()
    ).hexdigest()[:12]
    synth_dir = ARTIFACTS_DIR / "synth" / synth_key
    synth_dir.mkdir(parents=True, exist_ok=True)
    netlist_path = synth_dir / "netlist.json"
    stat_path = synth_dir / "stat.json"
    rel_netlist = str(netlist_path.relative_to(ROOT))
    rel_stat = str(stat_path.relative_to(ROOT))

    run_id = f"{bench_id}_{flow_name}_s{seed}_{synth_key}"
    log_dir = LOGS_DIR / run_id
    log_dir.mkdir(parents=True, exist_ok=True)

    synth_cached = 1 if netlist_path.exists() and netlist_path.stat().st_size > 0 and (not synth_only or stat_path.exists()) else 0
    synth_seconds = 0.0
    status = "success"

    if not synth_cached:
        read_cmds = " ".join(f"read_verilog -sv /work/{sf.relative_to(ROOT)};" for sf in src_files)
        yosys_script = (
            f"{read_cmds} synth_xilinx {flow['synth_args']} -top {top}{noiopad}; "
            f"tee -o /work/{rel_stat} stat -json; "
            f"write_json /work/{rel_netlist}"
        )
        rc, out, synth_seconds = run_podman(f"yosys -p '{yosys_script}'", timeout=300)
        (log_dir / "yosys.log").write_text(out)
        if rc != 0 or not netlist_path.exists():
            status = "synth_failed"

    netlist_hash = sha256_file(netlist_path)[:16] if netlist_path.exists() else None
    pnr_seconds = 0.0
    report: dict = {}

    if status == "success" and not synth_only:
        pnr_dir = ARTIFACTS_DIR / "pnr" / run_id
        pnr_dir.mkdir(parents=True, exist_ok=True)
        report_path = pnr_dir / "report.json"
        rel_report = str(report_path.relative_to(ROOT))
        extra = " ".join(flow["nextpnr_args"])
        xdc_rel = manifest.get("constraints", {}).get("xdc")
        xdc_opt = f"-o xdc=/work/{xdc_rel}" if xdc_rel else ""
        cmd = (
            f"nextpnr-xilinx --device {part} "
            f"--json /work/{rel_netlist} "
            f"{xdc_opt} "
            f"--freq {target_mhz:g} --seed {seed} "
            f"--timing-allow-fail "
            f"--report /work/{rel_report} {extra}".strip()
        )
        rc, out, pnr_seconds = run_podman(cmd, timeout=240)
        (log_dir / "nextpnr.log").write_text(out)
        if rc != 0 or not report_path.exists():
            status = "pnr_failed"
        else:
            report = json.loads(report_path.read_text())

    # Parse resource metrics: physical report when routed, Yosys stat.json when synth_only
    if synth_only and status == "success" and stat_path.exists():
        st = parse_yosys_stat(stat_path)
        lut_used, lut_avail = st["lut_used"], 17600
        ff_used, ff_avail = st["ff_used"], 35200
        dsp_used, dsp_avail = st["dsp_used"], 80
        bram36_used = st["bram36_used"]
        carry4_used = st["carry4_used"]
    else:
        lut_used, lut_avail = sum_util(report, ["LUT6", "LUT5", "LUT6_2"]) if report else (None, None)
        if report and lut_used == 0:
            lut_used, lut_avail = sum_util(report, ["SLICE_LUTX"])
        ff_used, ff_avail = sum_util(report, ["SLICE_FFX"]) if report else (None, None)
        if report and ff_used == 0:
            ff_used, ff_avail = sum_util(report, ["FDRE", "FDSE", "FDCE", "FDPE"])
        dsp_used, dsp_avail = sum_util(report, ["DSP48E1_DSP48E1", "DSP48E1"]) if report else (None, None)
        bram36_used, _ = sum_util(report, ["RAMB36E1_RAMB36E1", "RAMB36E1"]) if report else (0, None)
        carry4_used, _ = sum_util(report, ["CARRY4"]) if report else (0, None)

    fmax_mhz, setup_slack_ns = parse_fmax(report, clk_port) if report else (None, None)
    timing_pass = None
    if fmax_mhz is not None:
        timing_pass = 1 if fmax_mhz >= target_mhz else 0

    record = {
        "run_id": run_id,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "benchmark": bench_id,
        "family": manifest.get("family"),
        "category": manifest.get("category"),
        "part": part,
        "flow": flow_name,
        "seed": seed,
        "target_clock_mhz": target_mhz,
        "status": status,
        "timing_pass": timing_pass,
        "synth_cached": synth_cached,
        "synth_seconds": round(synth_seconds, 3),
        "pnr_seconds": round(pnr_seconds, 3),
        "total_seconds": round(synth_seconds + pnr_seconds, 3),
        "lut_used": lut_used,
        "lut_avail": lut_avail,
        "ff_used": ff_used,
        "ff_avail": ff_avail,
        "dsp_used": dsp_used,
        "dsp_avail": dsp_avail,
        "bram36_used": bram36_used if (report or (synth_only and status == "success")) else None,
        "carry4_used": carry4_used if (report or (synth_only and status == "success")) else None,
        "fmax_mhz": round(fmax_mhz, 2) if fmax_mhz is not None else None,
        "setup_slack_ns": round(setup_slack_ns, 3) if setup_slack_ns is not None else None,
        "source_hash": source_hash,
        "netlist_hash": netlist_hash,
        "yosys_version": yosys_v,
        "nextpnr_version": nextpnr_v,
        "log_dir": str(log_dir.relative_to(ROOT)),
    }

    conn.execute(
        """
        INSERT OR REPLACE INTO runs VALUES (
            :run_id, :timestamp, :benchmark, :family, :category, :part, :flow, :seed,
            :target_clock_mhz, :status, :timing_pass, :synth_cached, :synth_seconds,
            :pnr_seconds, :total_seconds, :lut_used, :lut_avail, :ff_used, :ff_avail,
            :dsp_used, :dsp_avail, :bram36_used, :carry4_used, :fmax_mhz, :setup_slack_ns,
            :source_hash, :netlist_hash, :yosys_version, :nextpnr_version, :log_dir, :raw_json
        )
        """,
        {**record, "raw_json": json.dumps(record)},
    )
    conn.commit()
    with JSONL_PATH.open("a") as f:
        f.write(json.dumps(record) + "\n")

    fmax_s = f"{record['fmax_mhz']:.1f} MHz" if record["fmax_mhz"] is not None else "n/a"
    cache_s = "cache" if synth_cached else f"{synth_seconds:.1f}s"
    print(f"[{status:12s}] {bench_id:12s} {flow_name:12s} s{seed}  LUT={lut_used} FF={ff_used} DSP={dsp_used} CARRY4={carry4_used} Fmax={fmax_s}  syn={cache_s} pnr={pnr_seconds:.1f}s")
    return record


def cmd_bench_run(args: argparse.Namespace) -> int:
    conn = init_db()
    yosys_v, nextpnr_v = get_tool_versions()
    m = find_manifest(args.id)
    rec = run_single(m, args.flow, args.seed, conn, yosys_v, nextpnr_v)
    return 0 if rec["status"] == "success" else 1


def cmd_bench_suite(args: argparse.Namespace) -> int:
    conn = init_db()
    yosys_v, nextpnr_v = get_tool_versions()
    flows = [x.strip() for x in args.flows.split(",") if x.strip()]
    seeds = [int(x.strip()) for x in args.seeds.split(",") if x.strip()]
    targets = [m for m in load_manifests() if args.category == "all" or m["category"] == args.category]
    if not targets:
        raise SystemExit(f"No benchmarks in category: {args.category}")
    failures = 0
    for m in targets:
        for fl in flows:
            for s in seeds:
                rec = run_single(m, fl, s, conn, yosys_v, nextpnr_v)
                if rec["status"] != "success":
                    failures += 1
    return 0 if failures == 0 else 1


def cmd_report(_args: argparse.Namespace) -> int:
    conn = init_db()
    rows = conn.execute(
        """
        SELECT benchmark, flow, seed, status, timing_pass, lut_used, ff_used, dsp_used,
               carry4_used, fmax_mhz, synth_seconds, pnr_seconds, synth_cached
        FROM runs ORDER BY benchmark, flow, seed
        """
    ).fetchall()
    if not rows:
        print("No runs recorded yet.")
        return 0
    hdr = f"{'benchmark':12s} {'flow':12s} {'seed':4s} {'status':10s} {'tm':3s} {'LUT':>5s} {'FF':>5s} {'DSP':>4s} {'C4':>4s} {'Fmax':>8s} {'syn':>6s} {'pnr':>6s}"
    print(hdr)
    print("-" * len(hdr))
    for r in rows:
        bench, fl, seed, st, tp, lut, ff, dsp, c4, fmax, syn, pnr, cached = r
        tp_s = "OK" if tp == 1 else ("NO" if tp == 0 else "-")
        fmax_s = f"{fmax:6.1f}" if fmax is not None else "   n/a"
        syn_s = " cache" if cached else f"{syn:5.2f}s"
        print(f"{bench:12s} {fl:12s} {seed:4d} {st:10s} {tp_s:3s} {str(lut):>5s} {str(ff):>5s} {str(dsp):>4s} {str(c4):>4s} {fmax_s:>8s} {syn_s:>6s} {pnr:5.2f}s")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor").set_defaults(func=cmd_doctor)

    hw = sub.add_parser("hw").add_subparsers(dest="hw_cmd", required=True)
    hw.add_parser("status").set_defaults(func=cmd_hw_status)

    b = sub.add_parser("bench").add_subparsers(dest="b_cmd", required=True)
    b.add_parser("list").set_defaults(func=cmd_bench_list)

    br = b.add_parser("run")
    br.add_argument("id")
    br.add_argument("--flow", default="default", choices=sorted(FLOWS))
    br.add_argument("--seed", type=int, default=1)
    br.set_defaults(func=cmd_bench_run)

    bs = b.add_parser("suite")
    bs.add_argument("category")
    bs.add_argument("--flows", default="default,abc9")
    bs.add_argument("--seeds", default="1,2")
    bs.set_defaults(func=cmd_bench_suite)

    sub.add_parser("report").set_defaults(func=cmd_report)

    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
