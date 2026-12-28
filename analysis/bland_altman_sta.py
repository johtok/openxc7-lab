#!/usr/bin/env python3
"""
Bland-Altman Agreement Analysis: nextpnr-xilinx STA vs Live EBAZ4205 Silicon Fmax
using our real `results/master_metrics.csv` dataset!
"""
from __future__ import annotations
import csv
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    rows = []
    with (ROOT / "results/master_metrics.csv").open() as f:
        for r in csv.DictReader(f):
            if r["silicon_fmax_mhz"]:
                rows.append((r["shell"], float(r["sta_fmax_mhz"]), float(r["silicon_fmax_mhz"]), int(r["dsp"])))

    diffs = np.array([sta - si for _, sta, si, _ in rows])
    print(f"=== Bland-Altman Agreement (STA - Silicon, n={len(rows)} live shells) ===")
    print(f"  ALL shells   : bias={diffs.mean():+6.2f} MHz  sd={diffs.std(ddof=1):6.2f}  95% LoA=[{diffs.mean()-1.96*diffs.std(ddof=1):+6.2f}, {diffs.mean()+1.96*diffs.std(ddof=1):+6.2f}] MHz")
    for label, fn in [("DSP==0 (fabric)", lambda d: d == 0), ("DSP>0  (MREG*)", lambda d: d > 0)]:
        dsub = np.array([sta - si for _, sta, si, d in rows if fn(d)])
        print(f"  {label:15s}: bias={dsub.mean():+6.2f} MHz  sd={dsub.std(ddof=1) if len(dsub)>1 else 0:6.2f}  n={len(dsub)}")


if __name__ == "__main__":
    main()
