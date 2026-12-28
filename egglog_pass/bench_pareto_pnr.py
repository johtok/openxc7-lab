#!/usr/bin/env python3
"""
5D PPA Pareto Benchmark: Post-Route nextpnr-xilinx (DSP, LUT, C4, FF, Fmax MHz)
on our auto-emitted egglog preference-vector Pareto frontier!

Wraps each Pareto kernel in a tiny deterministic LFSR->XOR-reduce register
harness (4 ports) so nextpnr-xilinx measures PURE internal register-to-register
critical-path Fmax on xc7z010clg400-1 without hitting package I/O pin limits!
"""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_pareto"
POINTS = ["kern_base", "kern_min_lut", "kern_bal_lut_50", "kern_bal_mid_60", "kern_bal_dsp_70", "kern_min_dsp"]


def write_wrapper(name: str) -> Path:
    wpath = WORK / f"wrap_{name}.v"
    outs = ", ".join(f"y{i}" for i in range(20))
    xor_terms = " ^ ".join(f"(^y{i})" for i in range(20))
    wpath.write_text(f"""`default_nettype none
module wrap_{name} (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output reg  obs
);
    reg [96:0] s = 97'h1_2345_6789_ABCD_EF01_2345_6789;
    always @(posedge clk) begin
        if (rst) s <= 97'h1_2345_6789_ABCD_EF01_2345_6789;
        else if (en) s <= {{s[95:0], s[96] ^ s[90] ^ s[73] ^ s[42]}};
    end
    wire [{19}:0] unused;
    wire [15:0] {outs};
    {name} u_dut (
        .clk(clk), .cond(s[96]),
        .a(s[15:0]), .b(s[31:16]), .c(s[47:32]),
        .w(s[63:48]), .x(s[79:64]), .y(s[95:80]),
        {", ".join(f".y{i}(y{i})" for i in range(20))}
    );
    always @(posedge clk) obs <= {xor_terms};
endmodule
`default_nettype wire
""")
    return wpath


def pnr_one(name: str) -> dict:
    vfile = WORK / f"{name}.v"
    wfile = write_wrapper(name)
    out = WORK / f"pnr_{name}"
    out.mkdir(parents=True, exist_ok=True)
    rel_v = vfile.relative_to(ROOT)
    rel_w = wfile.relative_to(ROOT)
    rel_o = out.relative_to(ROOT)
    t0 = time.monotonic()
    cmd = (
        f"set -eu; "
        f"yosys -Q -q -p \"read_verilog /work/{rel_v} /work/{rel_w}; "
        f"synth_xilinx -arch xc7 -top wrap_{name}; "
        f"write_json /work/{rel_o}/top.json\" >/work/{rel_o}/yosys.log 2>&1; "
        f"nextpnr-xilinx --device xc7z010clg400-1 -o xdc=/work/benchmarks/micro/ooc_harness.xdc --freq 100 --seed 1 "
        f"--timing-allow-fail --report /work/{rel_o}/report.json "
        f"--json /work/{rel_o}/top.json >/work/{rel_o}/nextpnr.log 2>&1"
    )
    subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:rw", "localhost/ebaz-openxc7:2026-11-28",
        "sh", "-c", cmd
    ], check=True)
    dt = time.monotonic() - t0
    rep = json.loads((out / "report.json").read_text())
    u = rep["utilization"]
    fmax = next(iter(rep.get("fmax", {}).values()), {}).get("achieved", 0.0)
    return {
        "name": name,
        "dsp": u.get("DSP48E1", {}).get("used", 0),
        "lut": u.get("SLICE_LUTX", {}).get("used", 0),
        "c4": u.get("CARRY4", {}).get("used", 0),
        "ff": u.get("SLICE_FFX", {}).get("used", 0),
        "fmax_mhz": round(fmax, 2),
        "wall_s": round(dt, 2),
    }


def main() -> None:
    rows = []
    for name in POINTS:
        print(f"Routing {name}...")
        r = pnr_one(name)
        rows.append(r)
        print(f"  {r['name']:16s}  DSP={r['dsp']:2d}  LUT={r['lut']:4d}  C4={r['c4']:4d}  FF={r['ff']:3d}  Fmax={r['fmax_mhz']:6.2f} MHz  ({r['wall_s']:.1f}s)")

    b = rows[0]
    print("\n=== 5D Post-Route PPA Pareto Frontier (nextpnr-xilinx, xc7z010clg400-1) ===")
    print(f"  {'Module':16s}  {'DSP':>3s}  {'LUT':>4s}  {'C4':>4s}  {'FF':>3s}  {'Fmax (MHz)':>10s}  {'Speedup':>7s}  {'LUT Cut':>7s}")
    for r in rows:
        sp = f"{r['fmax_mhz']/b['fmax_mhz']:.2f}x" if b["fmax_mhz"] > 0 else "n/a"
        lc = f"{(r['lut']-b['lut'])/b['lut']*100:+.1f}%" if b["lut"] > 0 else "n/a"
        print(f"  {r['name']:16s}  {r['dsp']:3d}  {r['lut']:4d}  {r['c4']:4d}  {r['ff']:3d}  {r['fmax_mhz']:10.2f}  {sp:>7s}  {lc:>7s}")

    (ROOT / "results/egglog_pareto_5d_pnr.json").write_text(json.dumps({"rows": rows}, indent=2))


if __name__ == "__main__":
    main()
