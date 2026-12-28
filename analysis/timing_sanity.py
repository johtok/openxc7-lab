#!/usr/bin/env python3
"""Audit routed runs in results/runs.sqlite against XC7Z010-1 datasheet Fmax ceilings."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "results" / "runs.sqlite"
OUT_JSON = ROOT / "results" / "timing_sanity.json"

# Xilinx DS187 (Zynq-7000 speed grade -1) hard-macro maximum clock ceilings (MHz).
DSP48E1_FMAX_MAX = 464.0
RAMB36E1_FMAX_MAX = 509.0
BUFG_FMAX_MAX = 628.0


def main() -> int:
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        """
        SELECT benchmark, flow, seed, lut_used, ff_used, dsp_used, bram36_used, fmax_mhz
        FROM runs WHERE status='success' AND fmax_mhz IS NOT NULL
        ORDER BY fmax_mhz DESC
        """
    ).fetchall()

    print(f"{'benchmark':28s} {'flow':14s} {'DSP':>3s} {'est_MHz':>8s} {'cap_MHz':>8s}  status")
    print("-" * 82)
    flagged = []
    all_rows = []
    for bench, fl, seed, lut, ff, dsp, bram, fmax in rows:
        cap = BUFG_FMAX_MAX
        reason = "BUFG"
        if dsp and dsp > 0:
            cap = min(cap, DSP48E1_FMAX_MAX)
            reason = "DSP48E1"
        if bram and bram > 0:
            cap = min(cap, RAMB36E1_FMAX_MAX)
            reason = "RAMB36E1" if cap == RAMB36E1_FMAX_MAX else reason
        over = fmax > cap
        tag = f"OVER {reason} (+{fmax - cap:.1f})" if over else "OK"
        rec = {
            "benchmark": bench, "flow": fl, "seed": seed,
            "dsp": dsp, "fmax_est_mhz": fmax, "ceiling_mhz": cap,
            "ceiling_reason": reason, "over_ceiling": over,
        }
        all_rows.append(rec)
        if over:
            flagged.append(rec)
        print(f"{bench:28s} {fl:14s} {dsp or 0:3d} {fmax:8.1f} {cap:8.1f}  {tag}")

    OUT_JSON.write_text(json.dumps({"total": len(all_rows), "flagged": len(flagged), "rows": all_rows}, indent=2) + "\n")
    print(f"\nAudit complete: {len(flagged)}/{len(all_rows)} runs exceed XC7Z010-1 hard-macro Fmax ceilings.")
    print(f"Saved {OUT_JSON.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
