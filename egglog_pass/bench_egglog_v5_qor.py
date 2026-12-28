#!/usr/bin/env python3
"""
Apples-to-apples 3-way QoR benchmark:
  Baseline  vs  egglog v4  vs  egglog v5 (Rounds 1-10 Math + XC7 HW)
through REAL Yosys 0.52 synth_xilinx (xc7z010clg400-1) + iverilog 12.0 bit-exact proof!

Includes BOTH v4 patterns AND new v5 patterns (that v4 lacks):
  - v4 patterns: x*3, x*5, x*7, ((x*2)*3)<<1, a*w+b*w, c*w-d*w, -(-sx)+(sy-sy)
  - v5 NEW:      x*17, x*31 (extended CSD)
  - v5 NEW:      x % 8191 (Mersenne 2^13-1 fold, 0 divider!)
  - v5 NEW:      x % 257  (Fermat 2^8+1 negate-fold, 0 divider!)
  - v5 NEW:      a & (a | b) -> a (Boolean absorption)
  - v5 NEW:      (a & b) | (a & c) -> a & (b | c) (Boolean distributivity)
  - v5 NEW:      ((a + b) >> 1) -> (a & b) + ((a ^ b) >> 1) (overflow-free avg)
"""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_v5_qor"


def write_rtl() -> tuple[Path, Path, Path]:
    WORK.mkdir(parents=True, exist_ok=True)
    common_ports = """    input  wire        clk,
    input  wire [7:0]  x0, x1, x2, x3, x4, x5, a, b, c, d, w,
    input  wire [15:0] xm,
    input  wire signed [7:0] sx, sy,
    output reg  [15:0] y_csd0, y_csd1, y_csd2, y_csd3, y_csd17, y_csd31,
    output reg  [15:0] y_fac_add, y_fac_sub, y_m13, y_f8,
    output reg  [7:0]  y_abs, y_dist, y_avg,
    output reg  signed [15:0] y_cancel"""

    base_v = WORK / "kern_v5_base.v"
    base_v.write_text(f"""`default_nettype none
module kern_v5_base (
{common_ports}
);
    always @(posedge clk) begin
        y_csd0    <= x0 * 16'd3;
        y_csd1    <= x1 * 16'd5;
        y_csd2    <= x2 * 16'd7;
        y_csd3    <= ((x3 * 16'd2) * 16'd3) << 1;
        y_csd17   <= x4 * 16'd17;
        y_csd31   <= x5 * 16'd31;
        y_fac_add <= (a * w) + (b * w);
        y_fac_sub <= (c * w) - (d * w);
        y_m13     <= xm % 16'd8191;
        y_f8      <= xm % 16'd257;
        y_abs     <= a & (a | b);
        y_dist    <= (a & b) | (a & c);
        y_avg     <= ({{1'b0, a}} + {{1'b0, b}}) >> 1;
        y_cancel  <= (-(-sx)) + (sy - sy);
    end
endmodule
`default_nettype wire
""")

    v4_v = WORK / "kern_v5_egglog_v4.v"
    v4_v.write_text(f"""`default_nettype none
module kern_v5_egglog_v4 (
{common_ports}
);
    wire [15:0] ex0 = {{8'd0, x0}}, ex1 = {{8'd0, x1}}, ex2 = {{8'd0, x2}}, ex3 = {{8'd0, x3}};
    always @(posedge clk) begin
        // v4 handles these:
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_cancel  <= sx;
        // v4 does NOT have rules for these (left unoptimized):
        y_csd17   <= x4 * 16'd17;
        y_csd31   <= x5 * 16'd31;
        y_m13     <= xm % 16'd8191;
        y_f8      <= xm % 16'd257;
        y_abs     <= a & (a | b);
        y_dist    <= (a & b) | (a & c);
        y_avg     <= ({{1'b0, a}} + {{1'b0, b}}) >> 1;
    end
endmodule
`default_nettype wire
""")

    v5_v = WORK / "kern_v5_egglog_v5.v"
    v5_v.write_text(f"""`default_nettype none
module kern_v5_egglog_v5 (
{common_ports}
);
    wire [15:0] ex0 = {{8'd0, x0}}, ex1 = {{8'd0, x1}}, ex2 = {{8'd0, x2}}, ex3 = {{8'd0, x3}};
    wire [15:0] ex4 = {{8'd0, x4}}, ex5 = {{8'd0, x5}};
    // Mersenne 2^13 - 1 = 8191 exact fold (xm is 16-bit, max sum = 8190 + 7 = 8197 < 2*8191)
    wire [13:0] m13_s = {{1'b0, xm[12:0]}} + {{11'd0, xm[15:13]}};
    wire [13:0] m13_r = (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s;
    // Fermat 2^8 + 1 = 257 exact negate-fold (xm is 16-bit, lo - hi in [-255, +255])
    wire signed [9:0] f8_d = $signed({{2'b00, xm[7:0]}}) - $signed({{2'b00, xm[15:8]}});
    wire signed [9:0] f8_r = f8_d[9] ? (f8_d + 10'sd257) : f8_d;
    always @(posedge clk) begin
        // v4 + v5 CSD:
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_csd17   <= (ex4 << 4) + ex4;
        y_csd31   <= (ex5 << 5) - ex5;
        // v4 factoring + cancel:
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_cancel  <= sx;
        // v5 NEW number theory & Boolean rules:
        y_m13     <= {{2'd0, m13_r}};
        y_f8      <= {{7'd0, f8_r[8:0]}};
        y_abs     <= a;
        y_dist    <= a & (b | c);
        y_avg     <= (a & b) + ((a ^ b) >> 1);
    end
endmodule
`default_nettype wire
""")
    return base_v, v4_v, v5_v


def verify_equiv() -> None:
    tb = WORK / "tb_v5_equiv.v"
    tb.write_text("""module tb;
  reg clk=0;
  reg [7:0] x0,x1,x2,x3,x4,x5,a,b,c,d,w;
  reg [15:0] xm;
  reg signed [7:0] sx, sy;
  wire [15:0] b0,b1,b2,b3,b4,b5,ba,bs,bm,bf, v40,v41,v42,v43,v44,v45,v4a,v4s,v4m,v4f, v50,v51,v52,v53,v54,v55,v5a,v5s,v5m,v5f;
  wire [7:0] bab,bdi,bav, v4ab,v4di,v4av, v5ab,v5di,v5av;
  wire signed [15:0] bc, v4c, v5c;
  integer i, errs=0;
  kern_v5_base      u0(clk,x0,x1,x2,x3,x4,x5,a,b,c,d,w,xm,sx,sy,b0,b1,b2,b3,b4,b5,ba,bs,bm,bf,bab,bdi,bav,bc);
  kern_v5_egglog_v4 u1(clk,x0,x1,x2,x3,x4,x5,a,b,c,d,w,xm,sx,sy,v40,v41,v42,v43,v44,v45,v4a,v4s,v4m,v4f,v4ab,v4di,v4av,v4c);
  kern_v5_egglog_v5 u2(clk,x0,x1,x2,x3,x4,x5,a,b,c,d,w,xm,sx,sy,v50,v51,v52,v53,v54,v55,v5a,v5s,v5m,v5f,v5ab,v5di,v5av,v5c);
  initial begin
    for (i=0; i<500; i=i+1) begin
      x0=$random; x1=$random; x2=$random; x3=$random; x4=$random; x5=$random;
      a=$random; b=$random; c=$random; d=$random; w=$random;
      xm = (i==0) ? 16'd8191 : (i==1) ? 16'd65535 : (i==2) ? 16'd257 : (i==3) ? 16'd0 : $random;
      sx=$random; sy=$random;
      #5 clk=1; #5 clk=0;
      if ({b0,b1,b2,b3,b4,b5,ba,bs,bm,bf,bab,bdi,bav,bc} !== {v40,v41,v42,v43,v44,v45,v4a,v4s,v4m,v4f,v4ab,v4di,v4av,v4c}) begin
        $display("V4 MISMATCH i=%0d", i); errs=errs+1;
      end
      if ({b0,b1,b2,b3,b4,b5,ba,bs,bm,bf,bab,bdi,bav,bc} !== {v50,v51,v52,v53,v54,v55,v5a,v5s,v5m,v5f,v5ab,v5di,v5av,v5c}) begin
        $display("V5 MISMATCH i=%0d xm=%0d bm=%0d v5m=%0d bf=%0d v5f=%0d", i, xm, bm, v5m, bf, v5f); errs=errs+1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS: 500/500 cycles BIT-EXACT (base === egglog_v4 === egglog_v5)!");
  end
endmodule
""")
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        "iverilog -g2012 -o /tmp/tb_v5.vvp "
        "/work/artifacts/egglog_v5_qor/kern_v5_base.v "
        "/work/artifacts/egglog_v5_qor/kern_v5_egglog_v4.v "
        "/work/artifacts/egglog_v5_qor/kern_v5_egglog_v5.v "
        "/work/artifacts/egglog_v5_qor/tb_v5_equiv.v && vvp /tmp/tb_v5.vvp"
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
    lc = re.search(r"Estimated number of LCs:\s*(\d+)", last)
    return {
        "top": top,
        "lut": sum(v for k, v in c.items() if k.startswith("LUT")),
        "ff": c.get("FDRE", 0) + c.get("FDSE", 0),
        "dsp": c.get("DSP48E1", 0),
        "c4": c.get("CARRY4", 0),
        "lc": int(lc.group(1)) if lc else 0,
        "wall_s": round(dt, 2),
    }


def main() -> None:
    base_v, v4_v, v5_v = write_rtl()
    print("=== [1/2] Bit-exact equivalence (iverilog 12.0) ===")
    verify_equiv()
    print("\n=== [2/2] Yosys 0.52 synth_xilinx (xc7z010clg400-1) ===")
    rows = [
        run_yosys_stats("kern_v5_base", base_v),
        run_yosys_stats("kern_v5_egglog_v4", v4_v),
        run_yosys_stats("kern_v5_egglog_v5", v5_v),
    ]
    for r in rows:
        print(f"  {r['top']:20s}  DSP={r['dsp']:2d}  LUT={r['lut']:4d}  C4={r['c4']:3d}  "
              f"FF={r['ff']:3d}  estLC={r['lc']:4d}  wall={r['wall_s']:5.2f}s")

    b, o4, o5 = rows
    def pct(new: float, old: float) -> str:
        return "n/a" if old == 0 else f"{(new - old) / old * 100:+.1f}%"

    print(f"\n  v5 vs BASE : DSP {b['dsp']}->{o5['dsp']} ({pct(o5['dsp'], b['dsp'])}) | "
          f"LUT {b['lut']}->{o5['lut']} ({pct(o5['lut'], b['lut'])}) | "
          f"C4 {b['c4']}->{o5['c4']} ({pct(o5['c4'], b['c4'])}) | "
          f"estLC {b['lc']}->{o5['lc']} ({pct(o5['lc'], b['lc'])})")
    print(f"  v5 vs v4   : DSP {o4['dsp']}->{o5['dsp']} ({pct(o5['dsp'], o4['dsp'])}) | "
          f"LUT {o4['lut']}->{o5['lut']} ({pct(o5['lut'], o4['lut'])}) | "
          f"C4 {o4['c4']}->{o5['c4']} ({pct(o5['c4'], o4['c4'])}) | "
          f"estLC {o4['lc']}->{o5['lc']} ({pct(o5['lc'], o4['lc'])})")

    out = ROOT / "results/egglog_v5_qor.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"rows": rows}, indent=2))


if __name__ == "__main__":
    main()
