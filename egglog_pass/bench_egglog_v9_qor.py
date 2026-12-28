#!/usr/bin/env python3
"""
QoR benchmark for NEW egglog v9 LLVM InstCombine + Hacker's Delight + CIRCT rules
through REAL Yosys 0.52 synth_xilinx (xc7z010clg400-1) + iverilog 12.0 proof!
"""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_v9_qor"


def write_rtl() -> tuple[Path, Path]:
    WORK.mkdir(parents=True, exist_ok=True)
    ports = """    input  wire        clk,
    input  wire        cond,
    input  wire [7:0]  a, b, c, w,
    input  wire [15:0] x, y,
    output reg  [15:0] y_xor2and, y_orand, y_subxor, y_selmul, y_seladd, y_diffsq, y_mask,
    output reg  [7:0]  y_xdist, y_cons,
    output reg         y_range"""

    base_v = WORK / "kern_v9_base.v"
    base_v.write_text(f"""`default_nettype none
module kern_v9_base (
{ports}
);
    always @(posedge clk) begin
        y_xor2and <= (x ^ y) + ((x & y) << 1);
        y_orand   <= (x | y) + (x & y);
        y_subxor  <= (x | y) - (x & y);
        y_selmul  <= cond ? (a * w) : (b * w);
        y_seladd  <= cond ? (x + y) : (x + {{8'd0, w}});
        y_diffsq  <= (a * a) - (b * b);
        y_mask    <= (x << 8) >> 8;
        y_xdist   <= (a & b) ^ (a & c);
        y_cons    <= (a & b) | ((~a) & c) | (b & c);
        y_range   <= (x >= 16'd10) && (x <= 16'd25);
    end
endmodule
`default_nettype wire
""")

    opt_v = WORK / "kern_v9_opt.v"
    opt_v.write_text(f"""`default_nettype none
module kern_v9_opt (
{ports}
);
    wire [7:0]  sel_ab = cond ? a : b;
    wire [15:0] sel_yw = cond ? y : {{8'd0, w}};
    wire signed [9:0] sum_ab  = $signed({{2'b00, a}}) + $signed({{2'b00, b}});
    wire signed [8:0] diff_ab = $signed({{1'b0, a}}) - $signed({{1'b0, b}});
    always @(posedge clk) begin
        y_xor2and <= x + y;
        y_orand   <= x + y;
        y_subxor  <= x ^ y;
        y_selmul  <= sel_ab * w;
        y_seladd  <= x + sel_yw;
        y_diffsq  <= sum_ab * diff_ab;
        y_mask    <= x & 16'h00FF;
        y_xdist   <= a & (b ^ c);
        y_cons    <= (a & b) | ((~a) & c);
        y_range   <= (x - 16'd10) <= 16'd15;
    end
endmodule
`default_nettype wire
""")
    return base_v, opt_v


def verify_equiv() -> None:
    tb = WORK / "tb_v9_equiv.v"
    tb.write_text("""module tb;
  reg clk=0, cond;
  reg [7:0] a, b, c, w;
  reg [15:0] x, y;
  wire [15:0] b0,b1,b2,b3,b4,b5,b6, o0,o1,o2,o3,o4,o5,o6;
  wire [7:0]  b7,b8, o7,o8;
  wire        b9, o9;
  integer i, errs=0;
  kern_v9_base u0(clk,cond,a,b,c,w,x,y,b0,b1,b2,b3,b4,b5,b6,b7,b8,b9);
  kern_v9_opt  u1(clk,cond,a,b,c,w,x,y,o0,o1,o2,o3,o4,o5,o6,o7,o8,o9);
  initial begin
    for (i=0; i<2000; i=i+1) begin
      cond=$random; a=$random; b=$random; c=$random; w=$random;
      x=(i==0)?0:(i==1)?9:(i==2)?10:(i==3)?25:(i==4)?26:(i==5)?65535:$random;
      y=$random;
      #5 clk=1; #5 clk=0;
      if ({b0,b1,b2,b3,b4,b5,b6,b7,b8,b9} !== {o0,o1,o2,o3,o4,o5,o6,o7,o8,o9}) begin
        $display("MISMATCH i=%0d x=%0d", i, x); errs=errs+1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS: 2000/2000 cycles BIT-EXACT (kern_v9_base === kern_v9_opt)!");
  end
endmodule
""")
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        "iverilog -g2012 -o /tmp/tb_v9.vvp "
        "/work/artifacts/egglog_v9_qor/kern_v9_base.v "
        "/work/artifacts/egglog_v9_qor/kern_v9_opt.v "
        "/work/artifacts/egglog_v9_qor/tb_v9_equiv.v && vvp /tmp/tb_v9.vvp"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print(r.stdout.strip())


def run_yosys_stats(top: str, vfile: Path) -> dict:
    rel = vfile.relative_to(ROOT)
    t0 = time.monotonic()
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
        "yosys", "-p",
        f"read_verilog /work/{rel}; synth_xilinx -arch xc7 -top {top} -noiopad; stat -top {top}"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    dt = time.monotonic() - t0
    last = r.stdout.split("Printing statistics.")[-1]
    c = {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s+(DSP48E1|CARRY4|LUT[1-6]|FDRE|FDSE|INV)\s+(\d+)", last, re.M)}
    return {
        "top": top,
        "dsp": c.get("DSP48E1", 0),
        "lut": sum(v for k, v in c.items() if k.startswith("LUT")),
        "c4": c.get("CARRY4", 0),
        "ff": c.get("FDRE", 0) + c.get("FDSE", 0),
        "wall_s": round(dt, 2),
    }


def main() -> None:
    base_v, opt_v = write_rtl()
    print("=== [1/2] Bit-exact equivalence (iverilog 12.0) ===")
    verify_equiv()
    print("\n=== [2/2] Yosys 0.52 synth_xilinx (xc7z010clg400-1) ===")
    b = run_yosys_stats("kern_v9_base", base_v)
    o = run_yosys_stats("kern_v9_opt", opt_v)
    for r in (b, o):
        print(f"  {r['top']:14s}  DSP={r['dsp']:2d}  LUT={r['lut']:3d}  C4={r['c4']:2d}  FF={r['ff']:3d}  wall={r['wall_s']:4.2f}s")
    def pct(n: float, old: float) -> str:
        return "n/a" if old == 0 else f"{(n - old) / old * 100:+.1f}%"
    print(f"\n  v9 vs BASE : DSP {b['dsp']}->{o['dsp']} ({pct(o['dsp'], b['dsp'])}) | LUT {b['lut']}->{o['lut']} ({pct(o['lut'], b['lut'])}) | C4 {b['c4']}->{o['c4']} ({pct(o['c4'], b['c4'])}) | FF {b['ff']}->{o['ff']} ({pct(o['ff'], b['ff'])})")
    (ROOT / "results/egglog_v9_qor.json").write_text(json.dumps({"rows": [b, o]}, indent=2))


if __name__ == "__main__":
    main()
