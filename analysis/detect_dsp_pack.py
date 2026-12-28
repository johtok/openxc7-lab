#!/usr/bin/env python3
"""Scan Yosys word-level RTLIL ($mul / $macc) for exact 2x-narrow DSP48E1 packing opportunities.

Exports pre-techmap JSON (before synth_xilinx lowers $mul to DSP48E1/LUTs) for every
manifest, finds narrow signed/unsigned multipliers (width <= 8), groups them by
shared operand bit-vector, and reports theoretical 2-for-1 DSP48E1 savings.
"""

from __future__ import annotations

from collections import defaultdict
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_DIR = ROOT / "benchmarks" / "manifests"
OUT_DIR = ROOT / "artifacts" / "rtlil_scan"
IMAGE = "localhost/ebaz-openxc7:2026-11-28"

# Skip wrapped variants that already manually pack or fail missing lambdalib
SKIP_IDS = {
    "pair_mul_int8_8_packed",
    "pair_mul_int8_8_dsp48",
    "pair_mul_int8_8_dsp48_fused",
    "lb_conv2d",
    "lb_epfl_bar",  # pure combinational shifter (0 $mul)
}


def run_pretechmap(manifest: dict, out_json: Path) -> bool:
    top = manifest["top"]
    files = [f"/work/{f}" for f in manifest["files"]]
    rel_out = f"/work/{out_json.relative_to(ROOT)}"
    script = (
        f"read_verilog -sv {' '.join(files)}; "
        f"hierarchy -check -top {top}; "
        f"proc; opt -fast; "
        f"write_json {rel_out}"
    )
    cmd = [
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "--cap-drop=all", "--security-opt=no-new-privileges",
        "-v", f"{ROOT}:/work:rw",
        IMAGE, "yosys", "-Q", "-q", "-p", script,
    ]
    rc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return rc.returncode == 0 and out_json.exists()


def sig_key(bits: list) -> tuple | None:
    if not bits:
        return None
    # Ignore pure constant-zero/const operands when grouping shared signals
    if all(isinstance(b, str) for b in bits):
        return None
    return tuple(bits)


def analyze_rtlil(data: dict, top: str) -> dict:
    # Walk all modules reachable from top (count instances weighted by occurrence)
    mods = data.get("modules", {})
    counts: dict[str, int] = defaultdict(int)

    def walk(mname: str, mult: int) -> None:
        if mname not in mods:
            return
        counts[mname] += mult
        for cell in mods[mname].get("cells", {}).values():
            ctype = cell.get("type", "")
            if ctype in mods:
                walk(ctype, mult)

    walk(top, 1)

    total_mul = 0
    narrow8_mul = 0
    narrow12_mul = 0
    packable_pairs = 0
    macc_cells = 0
    add_cells = 0
    widths: dict[str, int] = defaultdict(int)

    for mname, mult in counts.items():
        cells = mods[mname].get("cells", {})
        by_operand: dict[tuple, list[dict]] = defaultdict(list)
        local_narrow = []
        for cname, cell in cells.items():
            ctype = cell.get("type", "")
            if ctype in ("$add", "$sub"):
                add_cells += mult
            elif ctype == "$macc":
                macc_cells += mult
            elif ctype == "$mul":
                p = cell.get("parameters", {})
                aw = int(p.get("A_WIDTH", "0"), 2) if isinstance(p.get("A_WIDTH"), str) else int(p.get("A_WIDTH", 0))
                bw = int(p.get("B_WIDTH", "0"), 2) if isinstance(p.get("B_WIDTH"), str) else int(p.get("B_WIDTH", 0))
                asig = int(p.get("A_SIGNED", "0"), 2) if isinstance(p.get("A_SIGNED"), str) else int(p.get("A_SIGNED", 0))
                bsig = int(p.get("B_SIGNED", "0"), 2) if isinstance(p.get("B_SIGNED"), str) else int(p.get("B_SIGNED", 0))
                total_mul += mult
                wkey = f"{aw}x{bw}{'s' if (asig or bsig) else 'u'}"
                widths[wkey] += mult
                if max(aw, bw) <= 12:
                    narrow12_mul += mult
                if max(aw, bw) <= 8:
                    narrow8_mul += mult
                    conns = cell.get("connections", {})
                    ka = sig_key(conns.get("A", []))
                    kb = sig_key(conns.get("B", []))
                    rec = {"name": cname, "aw": aw, "bw": bw, "ka": ka, "kb": kb, "mult": mult}
                    local_narrow.append(rec)
                    if ka is not None:
                        by_operand[ka].append(rec)
                    if kb is not None and kb != ka:
                        by_operand[kb].append(rec)

        # Greedy maximum matching of shared-operand narrow8 $mul pairs
        used = set()
        # Sort buckets largest-first
        for _op, recs in sorted(by_operand.items(), key=lambda kv: -len(kv[1])):
            avail = [r for r in recs if r["name"] not in used]
            while len(avail) >= 2:
                r0 = avail.pop(0)
                r1 = avail.pop(0)
                used.add(r0["name"])
                used.add(r1["name"])
                packable_pairs += mult

    return {
        "total_mul": total_mul,
        "narrow8_mul": narrow8_mul,
        "narrow12_mul": narrow12_mul,
        "packable_pairs": packable_pairs,
        "saved_dsp_est": packable_pairs,
        "macc_cells": macc_cells,
        "add_cells": add_cells,
        "widths": dict(sorted(widths.items(), key=lambda kv: -kv[1])[:4]),
    }


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    results = []
    print(f"{'benchmark':20s} {'$mul':>5s} {'<=12b':>5s} {'<=8b':>5s} {'pairs':>5s} {'save%':>6s} {'$add':>6s}  top_widths")
    print("-" * 82)
    for p in sorted(MANIFEST_DIR.glob("*.json")):
        m = json.loads(p.read_text())
        bid = m["id"]
        if bid in SKIP_IDS:
            continue
        out_json = OUT_DIR / f"{bid}.json"
        if not out_json.exists():
            ok = run_pretechmap(m, out_json)
            if not ok:
                print(f"{bid:20s}  [pre-techmap failed]")
                continue
        data = json.loads(out_json.read_text())
        info = analyze_rtlil(data, m["top"])
        info["id"] = bid
        results.append(info)
        save_pct = (100.0 * info["saved_dsp_est"] / info["narrow8_mul"]) if info["narrow8_mul"] else 0.0
        wstr = ", ".join(f"{k}:{v}" for k, v in info["widths"].items()) or "-"
        print(f"{bid:20s} {info['total_mul']:5d} {info['narrow12_mul']:5d} {info['narrow8_mul']:5d} {info['packable_pairs']:5d} {save_pct:5.1f}% {info['add_cells']:6d}  {wstr}")

    out_summary = OUT_DIR / "summary.json"
    out_summary.write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nSaved {out_summary.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
