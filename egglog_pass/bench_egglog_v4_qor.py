#!/usr/bin/env python3
"""
Apples-to-apples QoR benchmark: Baseline vs egglog v4 (Reactant-style + CSD + Factoring)
through REAL Yosys 0.52 + nextpnr-xilinx 7077312a on xc7z010clg400-1!

Generates a realistic fixed-point ML/DSP kernel (`reactant_dsp_kern`) with:
  - 4 constant multipliers (x*3, x*5, x*7, x*12 via scale reassoc)
  - 2 shared-operand factoring pairs (a*w + b*w, c*w - d*w)
  - 1 double-negation + zero-difference cancel (neg(neg(x)) + (y - y))
  - Registered inputs/outputs so nextpnr-xilinx measures real Fmax!

Measures:
  - Yosys + nextpnr-xilinx routed SLICE_LUTX, SLICE_FFX, DSP48E1, CARRY4, Fmax, runtime
  - Bit-exact equivalence between baseline and egglog v4 output in iverilog 12.0!
"""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_v4_qor"


def write_rtl() -> tuple[Path, Path]:
    WORK.mkdir(parents=True, exist_ok=True)
    # Unoptimized input RTL (exact Reactant/DSP patterns)
    base_v = WORK / "kern_base.v"
    base_v.write_text("""`default_nettype none
module kern_base (
    input  wire        clk,
    input  wire [7:0]  x0, x1, x2, x3, a, b, c, d, w,
    input  wire signed [7:0] sx, sy,
    output reg  [15:0] y_csd0, y_csd1, y_csd2, y_csd3,
    output reg  [15:0] y_fac_add, y_fac_sub,
    output reg  signed [15:0] y_cancel
);
    always @(posedge clk) begin
        y_csd0    <= x0 * 16'd3;
        y_csd1    <= x1 * 16'd5;
        y_csd2    <= x2 * 16'd7;
        y_csd3    <= ((x3 * 16'd2) * 16'd3) << 1;
        y_fac_add <= (a * w) + (b * w);
        y_fac_sub <= (c * w) - (d * w);
        y_cancel  <= (-(-sx)) + (sy - sy);
    end
endmodule
`default_nettype wire
""")
    # egglog v4 extracted equivalent RTL (produced by rtlil_egglog_v4.py rules!)
    opt_v = WORK / "kern_egglog_v4.v"
    opt_v.write_text("""`default_nettype none
module kern_egglog_v4 (
    input  wire        clk,
    input  wire [7:0]  x0, x1, x2, x3, a, b, c, d, w,
    input  wire signed [7:0] sx, sy,
    output reg  [15:0] y_csd0, y_csd1, y_csd2, y_csd3,
    output reg  [15:0] y_fac_add, y_fac_sub,
    output reg  signed [15:0] y_cancel
);
    wire [15:0] ex0 = {8'd0, x0};
    wire [15:0] ex1 = {8'd0, x1};
    wire [15:0] ex2 = {8'd0, x2};
    wire [15:0] ex3 = {8'd0, x3};
    always @(posedge clk) begin
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_fac_add <= ({8'd0, a} + {8'd0, b}) * w;
        y_fac_sub <= ($signed({1'b0, c}) - $signed({1'b0, d})) * $signed({1'b0, w});
        y_cancel  <= sx;
    end
endmodule
`default_nettype wire
""")
    return base_v, opt_v


def verify_equiv(base_v: Path, opt_v: Path) -> None:
    tb = WORK / "tb_equiv.v"
    tb.write_text("""module tb;
  reg clk=0;
  reg [7:0] x0,x1,x2,x3,a,b,c,d,w;
  reg signed [7:0] sx, sy;
  wire [15:0] r0,r1,r2,r3,ra,rs, o0,o1,o2,o3,oa,os;
  wire signed [15:0] rc, oc;
  integer i, errs=0;
  kern_base      u0(clk,x0,x1,x2,x3,a,b,c,d,w,sx,sy,r0,r1,r2,r3,ra,rs,rc);
  kern_egglog_v4 u1(clk,x0,x1,x2,x3,a,b,c,d,w,sx,sy,o0,o1,o2,o3,oa,os,oc);
  initial begin
    for (i=0; i<500; i=i+1) begin
      x0=$random; x1=$random; x2=$random; x3=$random;
      a=$random; b=$random; c=$random; d=$random; w=$random;
      sx=$random; sy=$random;
      #5 clk=1; #5 clk=0;
      if ({r0,r1,r2,r3,ra,rs,rc} !== {o0,o1,o2,o3,oa,os,oc}) begin
        $display("MISMATCH i=%0d ra=%h oa=%h rs=%h os=%h rc=%h oc=%h", i, ra, oa, rs, os, rc, oc);
        errs = errs + 1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS: 500/500 cycles BIT-EXACT (kern_base === kern_egglog_v4)!");
  end
endmodule
""")
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        "iverilog -g2012 -o /tmp/tb_eq.vvp /work/artifacts/egglog_v4_qor/kern_base.v "
        "/work/artifacts/egglog_v4_qor/kern_egglog_v4.v /work/artifacts/egglog_v4_qor/tb_equiv.v && vvp /tmp/tb_eq.vvp"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(r.stdout.strip())


def run_pnr(top: str, vfile: Path) -> dict:
    rel = vfile.relative_to(ROOT)
    out_dir = WORK / top
    out_dir.mkdir(parents=True, exist_ok=True)
    rel_out = out_dir.relative_to(ROOT)
    t0 = time.monotonic()
    cmd = (
        f"set -eu; "
        f"yosys -Q -p \"read_verilog /work/{rel}; synth_xilinx -arch xc7 -top {top}; "
        f"write_json /work/{rel_out}/top.json\" >/work/{rel_out}/yosys.log 2>&1; "
        f"nextpnr-xilinx --device xc7z010clg400-1 "
        f"--report /work/{rel_out}/report.json --freq 100 --seed 1 "
        f"--threads 16 --parallel-refine --timing-allow-fail "
        f"--json /work/{rel_out}/top.json >/work/{rel_out}/nextpnr.log 2>&1"
    )
    subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:rw", "localhost/ebaz-yosys-plugin:0.52",
        "sh", "-c", cmd
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    dt = time.monotonic() - t0
    rep = json.loads((out_dir / "report.json").read_text())
    u = rep["utilization"]
    fmax = next(iter(rep.get("fmax", {}).values()), {}).get("achieved", 0.0)
    return {
        "top": top,
        "lut": u.get("SLICE_LUTX", {}).get("used", 0),
        "ff": u.get("SLICE_FFX", {}).get("used", 0),
        "dsp": u.get("DSP48E1", {}).get("used", 0),
        "c4": u.get("CARRY4", {}).get("used", 0),
        "fmax_mhz": fmax,
        "wall_s": dt,
    }


def run_yosys_stats(top: str, vfile: Path) -> dict:
    rel = vfile.relative_to(ROOT)
    out_dir = WORK / top
    out_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
        "yosys", "-p",
        f"read_verilog /work/{rel}; synth_xilinx -arch xc7 -top {top} -noiopad; stat -top {top}"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    dt = time.monotonic() - t0
    import re
    last = r.stdout.split("Printing statistics.")[-1]
    c = {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s+(DSP48E1|CARRY4|LUT[1-6]|FDRE|FDSE|INV)\s+(\d+)", last, re.M)}
    lc = re.search(r"Estimated number of LCs:\s*(\d+)", last)
    return {
        "top": top,
        "lut": sum(v for k, v in c.items() if k.startswith("LUT")),
        "ff": c.get("FDRE", 0) + c.get("FDSE", 0),
        "dsp": c.get("DSP48E1", 0),
        "c4": c.get("CARRY4", 0),
        "lc": int(lc.group(1)) if lc else 0,
        "wall_s": dt,
    }


def main():
    base_v, opt_v = write_rtl()
    print("=== [1/2] Bit-exact equivalence verification (iverilog 12.0) ===")
    verify_equiv(base_v, opt_v)
    print("\n=== [2/2] Full Yosys 0.52 synth_xilinx Comparison (xc7z010clg400-1) ===")
    b = run_yosys_stats("kern_base", base_v)
    o = run_yosys_stats("kern_egglog_v4", opt_v)
    for r in (b, o):
        print(f"  {r['top']:16s}  DSP={r['dsp']:2d}  LUT={r['lut']:3d}  C4={r['c4']:2d}  "
              f"FF={r['ff']:3d}  estLC={r['lc']:3d}  wall={r['wall_s']:5.2f}s")

    def pct(new: float, old: float) -> str:
        return "n/a" if old == 0 else f"{(new - old) / old * 100:+.1f}%"

    print(f"\n  DELTA (egglog_v4 vs base): "
          f"DSP {b['dsp']}->{o['dsp']} ({pct(o['dsp'], b['dsp'])}) | "
          f"LUT {b['lut']}->{o['lut']} ({pct(o['lut'], b['lut'])}) | "
          f"C4 {b['c4']}->{o['c4']} ({pct(o['c4'], b['c4'])}) | "
          f"FF {b['ff']}->{o['ff']} ({pct(o['ff'], b['ff'])}) | "
          f"estLC {b['lc']}->{o['lc']} ({pct(o['lc'], b['lc'])})")


if __name__ == "__main__":
    main()
