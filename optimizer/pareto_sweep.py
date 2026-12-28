#!/usr/bin/env python3
"""Multi-recipe synthesis & P&R Pareto sweep using runner/lab.py."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "runner"))
import lab  # noqa: E402

# Extend flows with flatten_abc9 and nextpnr timing-opt recipe
lab.FLOWS["abc9_timingopt"] = {
    "synth_args": "-arch xc7 -abc9",
    "nextpnr_args": ["-o", "timing-opt=5,20"],
    "description": "Yosys -abc9 + nextpnr-xilinx --vopt timing-opt=5,20",
}

BENCHMARKS = [
    "mac_int8_1",
    "dot_int8_8",
    "fir_int8_8",
    "pair_mul_int8_8",
    "pair_mul_int8_8_dsp48_fused",
    "pair_mul_int8_8_factored",
    "systolic_u8_4x4",
    "systolic_u8_4x4_packed",
    "systolic_u8_8x8",
    "systolic_u8_8x8_packed",
]
FLOWS = ["default", "abc9", "flatten_abc9", "abc9_timingopt"]


def is_dominated(a: dict, b: dict) -> bool:
    """True if b strictly dominates a on (min DSP, min LUT, max Fmax)."""
    b_dsp, a_dsp = b["dsp_used"], a["dsp_used"]
    b_lut, a_lut = b["lut_used"], a["lut_used"]
    b_fmax, a_fmax = b["fmax_mhz"] or 0.0, a["fmax_mhz"] or 0.0
    no_worse = b_dsp <= a_dsp and b_lut <= a_lut and b_fmax >= a_fmax
    strictly_better = b_dsp < a_dsp or b_lut < a_lut or b_fmax > a_fmax
    return no_worse and strictly_better


def main() -> int:
    conn = lab.init_db()
    yosys_v, nextpnr_v = lab.get_tool_versions()
    seed = 1

    print(f"Running Pareto sweep: {len(BENCHMARKS)} benchmarks x {len(FLOWS)} flows (seed={seed})")
    for bid in BENCHMARKS:
        m = lab.find_manifest(bid)
        for fl in FLOWS:
            lab.run_single(m, fl, seed, conn, yosys_v, nextpnr_v)

    print("\n=== PARETO FRONTIER PER BENCHMARK (seed=1: min DSP, min LUT, max Fmax) ===")
    summary = {}
    for bid in BENCHMARKS:
        rows = conn.execute(
            """
            SELECT flow, lut_used, ff_used, dsp_used, carry4_used, fmax_mhz, total_seconds
            FROM runs WHERE benchmark=? AND seed=? AND status='success'
            ORDER BY flow
            """,
            (bid, seed),
        ).fetchall()
        recs = [
            dict(
                flow=r[0], lut_used=r[1], ff_used=r[2], dsp_used=r[3],
                carry4_used=r[4], fmax_mhz=r[5], total_seconds=r[6],
            )
            for r in rows
            if r[0] in FLOWS
        ]
        frontier = [r for r in recs if not any(is_dominated(r, other) for other in recs if other is not r)]
        summary[bid] = {"all": recs, "pareto": frontier}
        fstr = " | ".join(
            f"{r['flow']} (LUT={r['lut_used']}, DSP={r['dsp_used']}, Fmax={r['fmax_mhz']:.1f}MHz)"
            for r in frontier
        )
        print(f"  {bid:28s}: {fstr}")

    out = ROOT / "results" / "pareto_summary.json"
    out.write_text(json.dumps(summary, indent=2) + "\n")
    print(f"\nSaved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
