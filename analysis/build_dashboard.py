#!/usr/bin/env python3
"""
build_dashboard.py — Generates a self-contained HTML Pareto + Roofline dashboard
(`docs/dashboard.html`) from real routed artifacts and verified live EBAZ4205
silicon measurements.
"""
from __future__ import annotations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SILICON = [
    ("Cortex-A9 scalar", 0.884, 0, 0, "CPU baseline"),
    ("Cortex-A9 XNOR32", 28.37, 0, 0, "CPU BNN (-O3)"),
    ("u2_240mac (80 DSP)", 64.00, 1236, 80, "133.33 MHz silicon"),
    ("u1_400mac (80 DSP)", 128.00, 953, 80, "160.00 MHz silicon"),
    ("bnn12k (92.9% LUT)", 2810.0, 16348, 0, "114.29 MHz silicon"),
]

QNN = [
    ("Cortex-A9 C -O3", 0.142, "#94a3b8"),
    ("Ryzen AI 7 350 ORT", 0.107, "#60a5fa"),
    ("qnn_dsp (1x, 8 DSP)", 1.98, "#34d399"),
    ("qnn_4x (4x, 32 DSP)", 7.90, "#10b981"),
    ("qnn_10x (10x, 80 DSP)", 14.11, "#059669"),
]


def main() -> None:
    rows = []
    for rep_p in sorted((ROOT / "artifacts/shells").glob("*/report.json")):
        r = json.loads(rep_p.read_text())
        u = r.get("utilization", {})
        f = next(iter(r.get("fmax", {}).values()), {}).get("achieved", 0.0)
        rows.append((
            rep_p.parent.name,
            u.get("SLICE_LUTX", {}).get("used", 0),
            u.get("SLICE_FFX", {}).get("used", 0),
            u.get("DSP48E1", {}).get("used", 0),
            u.get("CARRY4", {}).get("used", 0),
            f,
        ))

    # Build QNN bar SVG
    max_q = max(v for _, v, _ in QNN)
    qbars = []
    for idx, (label, val, col) in enumerate(QNN):
        y = 26 + idx * 36
        w = max(4, int(val / max_q * 400))
        qbars.append(
            f'<text x="10" y="{y+16}" fill="#e2e8f0" font-size="12">{label}</text>'
            f'<rect x="195" y="{y}" width="{w}" height="22" rx="4" fill="{col}"/>'
            f'<text x="{203+w}" y="{y+16}" fill="#f8fafc" font-size="12" font-weight="600">{val:.2f}M inf/s</text>'
        )

    # Build throughput log-scale SVG
    import math
    tbars = []
    for idx, (label, gops, lut, dsp, note) in enumerate(SILICON):
        y = 26 + idx * 36
        w = max(12, int((math.log10(gops) + 0.2) / 3.8 * 400))
        col = "#f59e0b" if "DSP" in label else ("#a78bfa" if "bnn" in label else "#64748b")
        tbars.append(
            f'<text x="10" y="{y+16}" fill="#e2e8f0" font-size="12">{label}</text>'
            f'<rect x="195" y="{y}" width="{w}" height="22" rx="4" fill="{col}"/>'
            f'<text x="{203+w}" y="{y+16}" fill="#f8fafc" font-size="12" font-weight="600">{gops:,.2f} GOP/s ({note})</text>'
        )

    tr = "\n".join(
        f"<tr><td>{n}</td><td>{l:,}</td><td>{ff:,}</td><td>{d}</td><td>{c:,}</td><td>{fm:.2f} MHz</td></tr>"
        for n, l, ff, d, c, fm in rows
    )

    html = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>OpenXC7 Lab — Live EBAZ4205 Silicon Dashboard</title>
<style>
  body {{ font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 28px; }}
  h1, h2 {{ color: #f8fafc; }}
  .grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(640px, 1fr)); gap: 20px; }}
  .card {{ background: #1e293b; border-radius: 12px; padding: 18px; border: 1px solid #334155; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 8px; font-size: 13px; }}
  th, td {{ padding: 7px 10px; border-bottom: 1px solid #334155; text-align: right; }}
  th:first-child, td:first-child {{ text-align: left; }}
  .kpi {{ display: flex; gap: 14px; flex-wrap: wrap; margin: 14px 0 22px; }}
  .pill {{ background: #1e293b; border: 1px solid #334155; border-radius: 10px; padding: 12px 18px; }}
  .pill b {{ font-size: 22px; color: #34d399; display: block; }}
</style></head><body>
<h1>OpenXC7 Lab — EBAZ4205 (XC7Z010) Verified Silicon Dashboard</h1>
<div class="kpi">
  <div class="pill"><b>2.81 TOP/s</b>bnn12k @ 114.29 MHz (3,177x A9)</div>
  <div class="pill"><b>14.11M inf/s</b>qnn_10x @ 114.29 MHz (132.1x Ryzen ORT)</div>
  <div class="pill"><b>128.0 GOP/s</b>u1_400mac @ 160.00 MHz (80/80 DSP)</div>
  <div class="pill"><b>13 .so passes</b>Yosys 0.52 + egglog v4 + Z3/Bitwuzla</div>
</div>
<div class="grid">
  <div class="card"><h2>Log-Scale Live Throughput (GOP/s)</h2>
    <svg width="700" height="{40 + len(SILICON)*36}">{''.join(tbars)}</svg></div>
  <div class="card"><h2>ONNX qnn_digits Inference (M inf/s)</h2>
    <svg width="680" height="{40 + len(QNN)*36}">{''.join(qbars)}</svg></div>
</div>
<div class="card" style="margin-top:20px"><h2>Routed Shells (`nextpnr-xilinx 7077312a`)</h2>
  <table><tr><th>Shell</th><th>SLICE_LUTX</th><th>SLICE_FFX</th><th>DSP48E1</th><th>CARRY4</th><th>STA Fmax*</th></tr>{tr}</table>
  <p style="font-size:12px;color:#94a3b8">*See analysis/dsp48e1_sta_audit.py for DSP48E1 MREG=0 STA caveats vs live SLCR-verified silicon Fmax.</p>
</div></body></html>"""
    out = ROOT / "docs/dashboard.html"
    out.write_text(html)
    print(f"Wrote self-contained dashboard -> {out.relative_to(ROOT)} ({len(rows)} routed shells)")


if __name__ == "__main__":
    main()
