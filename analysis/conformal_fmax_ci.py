#!/usr/bin/env python3
"""
Distribution-Free Conformal Prediction 90% Interval for Routed Fmax
on our real `results/master_metrics.csv` dataset (pure-fabric STA vs silicon).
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

    # Split residuals into pure-fabric (DSP==0) vs DSP-heavy (DSP>0)
    print("=== Conformal Prediction Residuals: nextpnr-xilinx STA vs Live EBAZ4205 Silicon ===")
    for grp, flt in [("Pure-fabric (DSP==0)", lambda d: d == 0), ("DSP48E1 (MREG=0)", lambda d: d > 0)]:
        sub = [(n, s, si, abs(si - s)) for n, s, si, d in rows if flt(d)]
        if not sub:
            continue
        res = np.array([x[3] for x in sub])
        alpha = 0.10
        q_idx = min(len(res) - 1, int(np.ceil((len(res) + 1) * (1 - alpha))) - 1)
        q_hat = float(np.sort(res)[q_idx])
        print(f"  [{grp:20s}] n={len(sub)}  abs_err={[round(x,2) for x in res]}  90% conformal band = +/-{q_hat:.2f} MHz")


if __name__ == "__main__":
    main()
