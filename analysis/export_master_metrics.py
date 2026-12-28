#!/usr/bin/env python3
"""
export_master_metrics.py — Aggregates all routed shells (`artifacts/shells/*/report.json`)
and verified live EBAZ4205 silicon measurements into:
  - results/master_metrics.csv
  - results/master_metrics.sqlite
"""
from __future__ import annotations
import csv
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SILICON = {
    "ebaz_gpio_u1_400mac": (160.00, 128.00, "GOP/s", "0xEF258083"),
    "ebaz_gpio_u1_400mac_mreg1": (160.00, 128.00, "GOP/s", "0xCF92C043"),
    "ebaz_gpio_u1_400mac_pipe": (160.00, 128.00, "GOP/s", "0x93F25803"),
    "ebaz_gpio_u1_400mac_ptree": (266.67, 213.33, "GOP/s", "0xAF258083"),
    "ebaz_gpio_u1_400mac_mmcm": (282.35, 225.88, "GOP/s", "0xFF258083 (100/100)"),
    "ebaz_gpio_hybrid_lut_dsp": (114.29, 2432.1, "GOP/s", "0xFBDBFD73"),
    "ebaz_gpio_hybrid_dualclk": (200.00, 1798.4, "GOP/s", "DSP=0xFF258083 BNN=0xF91396B3"),
    "ebaz_gp0_bram_stream": (200.00, 33.24, "MiB/s", "0xC1D0F581 (exact)"),
    "ebaz_hp0_dma_bench": (200.00, 516.3, "MiB/s", "8192/8192 exact DDR3"),
    "ebaz_hp0_dma_pipe": (200.00, 1494.9, "MiB/s", "7.84 B/cyc (45.0x vs GP0!)"),
    "ebaz_hp01_dma_pipe": (160.00, 1969.7, "MiB/s", "96.8% DDR3-1066 peak! (59.3x vs GP0)"),
    "ebaz_gp0_qnn_infer": (160.00, 0.835, "M inf/s", "5158/10000 (Y1 hi16 bug)"),
    "ebaz_gp0_fp_engine": (160.00, 26.40, "MOP/s", "2000/2000 exact MXFP4"),
    "ebaz_gpio_bf16_mac": (177.78, 28.44, "G-mult/s", "0xE3FFC733 (2-lane DSP)"),
    "ebaz_gpio_bf16_mmcm": (184.62, 29.54, "G-mult/s", "0xE1FFE393 (MREG=1,PREG=0)"),
    "ebaz_gpio_bf16_mmcm_mreg1": (200.00, 32.00, "G-mult/s", "0xE0FFF1C3 (MREG=1,PREG=1)"),
    "ebaz_gpio_mxfp4_mac": (100.00, 51.20, "GOP/s", "0xDAA46C33 (0 DSP)"),
    "ebaz_gpio_u2_240mac": (133.33, 64.00, "GOP/s", "0xDA1A4DB3"),
    "ebaz_gpio_qnn_dsp": (160.00, 1.98, "M inf/s", "16/16 exact"),
    "ebaz_gpio_qnn_4x": (160.00, 7.90, "M inf/s", "0xA4C97303"),
    "ebaz_gpio_qnn_10x": (114.29, 14.11, "M inf/s", "0xBAFFFFF3"),
    "ebaz_gpio_qnn_10x_lutopt": (114.29, 14.11, "M inf/s", "0xBAFFFFF3"),
    "ebaz_gpio_bnn12k": (114.29, 2810.0, "GOP/s", "0xCE082703"),
    "ebaz_gpio_bnn12k_qclone": (123.08, 3020.0, "GOP/s", "0xBF041383"),
    "ebaz_gpio_bnn12k_x16": (123.08, 3020.0, "GOP/s", "0xCF041383 (100/100; 13/100@133MHz)"),
    "ebaz_gpio_kws": (100.00, 1.60, "GOP/s", "0xF8308A93"),
}


def main() -> None:
    out_dir = ROOT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = []
    for rep_p in sorted((ROOT / "artifacts/shells").glob("*/report.json")):
        name = rep_p.parent.name
        r = json.loads(rep_p.read_text())
        u = r.get("utilization", {})
        sta_fmax = next(iter(r.get("fmax", {}).values()), {}).get("achieved", 0.0)
        si = SILICON.get(name)
        rows.append({
            "shell": name,
            "lut": u.get("SLICE_LUTX", {}).get("used", 0),
            "ff": u.get("SLICE_FFX", {}).get("used", 0),
            "dsp": u.get("DSP48E1", {}).get("used", 0),
            "carry4": u.get("CARRY4", {}).get("used", 0),
            "sta_fmax_mhz": round(sta_fmax, 2),
            "silicon_fmax_mhz": si[0] if si else None,
            "silicon_perf": si[1] if si else None,
            "silicon_unit": si[2] if si else "",
            "silicon_sig": si[3] if si else "",
        })

    csv_p = out_dir / "master_metrics.csv"
    with csv_p.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    db_p = out_dir / "master_metrics.sqlite"
    if db_p.exists():
        db_p.unlink()
    con = sqlite3.connect(db_p)
    con.execute("""CREATE TABLE shells (
        shell TEXT PRIMARY KEY, lut INT, ff INT, dsp INT, carry4 INT,
        sta_fmax_mhz REAL, silicon_fmax_mhz REAL, silicon_perf REAL,
        silicon_unit TEXT, silicon_sig TEXT
    )""")
    con.executemany(
        "INSERT INTO shells VALUES (?,?,?,?,?,?,?,?,?,?)",
        [tuple(r.values()) for r in rows],
    )
    con.commit()
    con.close()
    print(f"Exported {len(rows)} shells -> {csv_p.relative_to(ROOT)} & {db_p.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
