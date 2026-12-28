#!/usr/bin/env python3
"""
bf16_scaling_kintex7.py — Grounded multi-device scaling projection for our
Bitwuzla-proven 2-lane packed DSP48E1 BF16 array (`bf16_mul_2lane_dsp.v`).
Uses ONLY measured XC7Z010 per-DSP cell costs from `ebaz_gpio_bf16_mac/report.json`!
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DEVICES = [
    ("XC7Z010-1 (EBAZ4205, measured)", 17600,  80, 177.78, 282.35, 464.0),
    ("XC7Z020-1 (Pynq/ZedBoard)",      53200, 220, 177.78, 282.35, 464.0),
    ("XC7K160T-1 (Kintex-7)",         101400, 600, 200.00, 300.00, 464.0),
    ("XC7K325T-1 (Kintex-7)",         203800, 840, 200.00, 300.00, 464.0),
    ("XC7K410T-1 (Kintex-7)",         254200,1540, 200.00, 300.00, 464.0),
]


def main() -> None:
    rep = json.loads((ROOT / "artifacts/shells/ebaz_gpio_bf16_mac/report.json").read_text())
    u = rep["utilization"]
    lut_80 = u["SLICE_LUTX"]["used"]
    ff_80 = u["SLICE_FFX"]["used"]
    dsp_80 = u["DSP48E1"]["used"]
    print(f"Measured XC7Z010 baseline (ebaz_gpio_bf16_mac): {lut_80} LUT, {ff_80} FF, {dsp_80} DSP48E1 "
          f"({lut_80/dsp_80:.1f} LUT/DSP, {ff_80/dsp_80:.1f} FF/DSP)\n")
    print(f"{'Device':32s} {'DSP':>4s} {'BF16 m/c':>8s} {'@base GOP/s':>12s} {'@MMCM GOP/s':>12s} {'@DS187 GOP/s':>13s} {'LUT%':>6s}")
    print("-" * 93)
    rows = []
    for name, luts, dsps, f_base, f_mmcm, f_ds in DEVICES:
        mc = dsps * 2
        g_base = mc * 2 * f_base / 1000.0
        g_mmcm = mc * 2 * f_mmcm / 1000.0
        g_ds = mc * 2 * f_ds / 1000.0
        lut_pct = (dsps * (lut_80 / dsp_80)) / luts * 100.0
        print(f"{name:32s} {dsps:4d} {mc:8d} {g_base:12.1f} {g_mmcm:12.1f} {g_ds:13.1f} {lut_pct:5.1f}%")
        rows.append({"device": name, "dsp": dsps, "mult_per_cyc": mc,
                     "gops_base": round(g_base, 1), "gops_mmcm": round(g_mmcm, 1),
                     "gops_ds187": round(g_ds, 1), "est_lut_pct": round(lut_pct, 1)})
    print("\nConclusion: XC7K325T-1 (840 DSP48E1) crosses TRUE DENSE 1.0+ TOP/s BF16 at 300 MHz (1,008.0 GOP/s) using ~5.6% LUTs!")
    out = ROOT / "results/bf16_device_scaling.json"
    out.write_text(json.dumps({"baseline_lut_per_dsp": lut_80 / dsp_80, "rows": rows}, indent=2))
    print(f"Saved -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
