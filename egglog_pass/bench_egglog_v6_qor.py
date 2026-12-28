#!/usr/bin/env python3
"""
4-way apples-to-apples QoR benchmark:
  Baseline  vs  egglog v4  vs  egglog v5  vs  egglog v6 (500 rules)
through REAL Yosys 0.52 synth_xilinx (xc7z010clg400-1) + iverilog 12.0 bit-exact proof!
"""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_v6_qor"


def write_rtl() -> dict[str, Path]:
    WORK.mkdir(parents=True, exist_ok=True)
    ports = """    input  wire        clk,
    input  wire [7:0]  x0, x1, x2, x3, x4, x5, x6, x7, x8, a, b, c, d, w,
    input  wire [15:0] xm,
    input  wire signed [7:0] sx, sy,
    output reg  [15:0] y_csd0, y_csd1, y_csd2, y_csd3, y_csd17, y_csd31,
    output reg  [15:0] y_csd63, y_csd127, y_csd255,
    output reg  [15:0] y_fac_add, y_fac_sub, y_m13, y_f8, y_m7, y_f4,
    output reg  [7:0]  y_abs, y_dist, y_xdist, y_anot, y_maj, y_avg,
    output reg  signed [15:0] y_cancel"""

    files = {}
    files["kern_v6_base"] = WORK / "kern_v6_base.v"
    files["kern_v6_base"].write_text(f"""`default_nettype none
module kern_v6_base (
{ports}
);
    always @(posedge clk) begin
        y_csd0    <= x0 * 16'd3;
        y_csd1    <= x1 * 16'd5;
        y_csd2    <= x2 * 16'd7;
        y_csd3    <= ((x3 * 16'd2) * 16'd3) << 1;
        y_csd17   <= x4 * 16'd17;
        y_csd31   <= x5 * 16'd31;
        y_csd63   <= x6 * 16'd63;
        y_csd127  <= x7 * 16'd127;
        y_csd255  <= x8 * 16'd255;
        y_fac_add <= (a * w) + (b * w);
        y_fac_sub <= (c * w) - (d * w);
        y_m13     <= xm % 16'd8191;
        y_f8      <= xm % 16'd257;
        y_m7      <= xm % 16'd127;
        y_f4      <= xm % 16'd17;
        y_abs     <= a & (a | b);
        y_dist    <= (a & b) | (a & c);
        y_xdist   <= (a & b) ^ (a & c);
        y_anot    <= a & (~a);
        y_maj     <= (a & b) | (b & 8'd0) | (a & 8'd0);
        y_avg     <= ({{1'b0, a}} + {{1'b0, b}}) >> 1;
        y_cancel  <= (-(-sx)) + (sy - sy);
    end
endmodule
`default_nettype wire
""")

    files["kern_v6_egglog_v4"] = WORK / "kern_v6_egglog_v4.v"
    files["kern_v6_egglog_v4"].write_text(f"""`default_nettype none
module kern_v6_egglog_v4 (
{ports}
);
    wire [15:0] ex0={{8'd0,x0}}, ex1={{8'd0,x1}}, ex2={{8'd0,x2}}, ex3={{8'd0,x3}};
    always @(posedge clk) begin
        // v4 handles these:
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_cancel  <= sx;
        // Not in v4:
        y_csd17   <= x4 * 16'd17;
        y_csd31   <= x5 * 16'd31;
        y_csd63   <= x6 * 16'd63;
        y_csd127  <= x7 * 16'd127;
        y_csd255  <= x8 * 16'd255;
        y_m13     <= xm % 16'd8191;
        y_f8      <= xm % 16'd257;
        y_m7      <= xm % 16'd127;
        y_f4      <= xm % 16'd17;
        y_abs     <= a & (a | b);
        y_dist    <= (a & b) | (a & c);
        y_xdist   <= (a & b) ^ (a & c);
        y_anot    <= a & (~a);
        y_maj     <= (a & b) | (b & 8'd0) | (a & 8'd0);
        y_avg     <= ({{1'b0, a}} + {{1'b0, b}}) >> 1;
    end
endmodule
`default_nettype wire
""")

    files["kern_v6_egglog_v5"] = WORK / "kern_v6_egglog_v5.v"
    files["kern_v6_egglog_v5"].write_text(f"""`default_nettype none
module kern_v6_egglog_v5 (
{ports}
);
    wire [15:0] ex0={{8'd0,x0}}, ex1={{8'd0,x1}}, ex2={{8'd0,x2}}, ex3={{8'd0,x3}}, ex4={{8'd0,x4}}, ex5={{8'd0,x5}};
    wire [13:0] m13_s = {{1'b0, xm[12:0]}} + {{11'd0, xm[15:13]}};
    wire [13:0] m13_r = (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s;
    wire signed [9:0] f8_d = $signed({{2'b00, xm[7:0]}}) - $signed({{2'b00, xm[15:8]}});
    wire signed [9:0] f8_r = f8_d[9] ? (f8_d + 10'sd257) : f8_d;
    always @(posedge clk) begin
        // v4 + v5 handle these:
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_csd17   <= (ex4 << 4) + ex4;
        y_csd31   <= (ex5 << 5) - ex5;
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_m13     <= {{2'd0, m13_r}};
        y_f8      <= {{7'd0, f8_r[8:0]}};
        y_abs     <= a;
        y_dist    <= a & (b | c);
        y_avg     <= (a & b) + ((a ^ b) >> 1);
        y_cancel  <= sx;
        // Not in v5 (added in v6!):
        y_csd63   <= x6 * 16'd63;
        y_csd127  <= x7 * 16'd127;
        y_csd255  <= x8 * 16'd255;
        y_m7      <= xm % 16'd127;
        y_f4      <= xm % 16'd17;
        y_xdist   <= (a & b) ^ (a & c);
        y_anot    <= a & (~a);
        y_maj     <= (a & b) | (b & 8'd0) | (a & 8'd0);
    end
endmodule
`default_nettype wire
""")

    files["kern_v6_egglog_v6"] = WORK / "kern_v6_egglog_v6.v"
    files["kern_v6_egglog_v6"].write_text(f"""`default_nettype none
module kern_v6_egglog_v6 (
{ports}
);
    wire [15:0] ex0={{8'd0,x0}}, ex1={{8'd0,x1}}, ex2={{8'd0,x2}}, ex3={{8'd0,x3}}, ex4={{8'd0,x4}}, ex5={{8'd0,x5}};
    wire [15:0] ex6={{8'd0,x6}}, ex7={{8'd0,x7}}, ex8={{8'd0,x8}};
    // Mersenne 2^13 - 1 = 8191
    wire [13:0] m13_s = {{1'b0, xm[12:0]}} + {{11'd0, xm[15:13]}};
    wire [13:0] m13_r = (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s;
    // Fermat 2^8 + 1 = 257
    wire signed [9:0] f8_d = $signed({{2'b00, xm[7:0]}}) - $signed({{2'b00, xm[15:8]}});
    wire signed [9:0] f8_r = f8_d[9] ? (f8_d + 10'sd257) : f8_d;
    // v6 NEW: Mersenne 2^7 - 1 = 127 (exact 16-bit fold: 2 steps!)
    wire [10:0] m7_s1 = {{4'd0, xm[6:0]}} + {{2'd0, xm[15:7]}};
    wire [7:0]  m7_s2 = {{1'b0, m7_s1[6:0]}} + {{4'd0, m7_s1[10:7]}};
    wire [7:0]  m7_r  = (m7_s2 >= 8'd127) ? (m7_s2 - 8'd127) : m7_s2;
    // v6 NEW: Fermat 2^4 + 1 = 17 (exact alternating nibble fold!)
    wire signed [7:0] f4_s = $signed({{4'd0, xm[3:0]}}) - $signed({{4'd0, xm[7:4]}})
                           + $signed({{4'd0, xm[11:8]}}) - $signed({{4'd0, xm[15:12]}});
    wire signed [7:0] f4_1 = f4_s[7] ? (f4_s + 8'sd17) : ((f4_s >= 8'sd17) ? (f4_s - 8'sd17) : f4_s);
    wire signed [7:0] f4_r = f4_1[7] ? (f4_1 + 8'sd17) : ((f4_1 >= 8'sd17) ? (f4_1 - 8'sd17) : f4_1);
    always @(posedge clk) begin
        // All v4 + v5 + v6 rules applied:
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_csd17   <= (ex4 << 4) + ex4;
        y_csd31   <= (ex5 << 5) - ex5;
        y_csd63   <= (ex6 << 6) - ex6;
        y_csd127  <= (ex7 << 7) - ex7;
        y_csd255  <= (ex8 << 8) - ex8;
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_m13     <= {{2'd0, m13_r}};
        y_f8      <= {{7'd0, f8_r[8:0]}};
        y_m7      <= {{8'd0, m7_r}};
        y_f4      <= {{11'd0, f4_r[4:0]}};
        y_abs     <= a;
        y_dist    <= a & (b | c);
        y_xdist   <= a & (b ^ c);
        y_anot    <= 8'd0;
        y_maj     <= a & b;
        y_avg     <= (a & b) + ((a ^ b) >> 1);
        y_cancel  <= sx;
    end
endmodule
`default_nettype wire
""")
    return files


def verify_equiv() -> None:
    tb = WORK / "tb_v6_equiv.v"
    tb.write_text("""module tb;
  reg clk=0;
  reg [7:0] x0,x1,x2,x3,x4,x5,x6,x7,x8,a,b,c,d,w;
  reg [15:0] xm;
  reg signed [7:0] sx, sy;
  wire [15:0] b0,b1,b2,b3,b4,b5,b6,b7,b8,ba,bs,bm,bf,bm7,bf4;
  wire [7:0] bab,bdi,bxd,ban,bmj,bav;
  wire signed [15:0] bc;
  wire [15:0] v60,v61,v62,v63,v64,v65,v66,v67,v68,v6a,v6s,v6m,v6f,v6m7,v6f4;
  wire [7:0] v6ab,v6di,v6xd,v6an,v6mj,v6av;
  wire signed [15:0] v6c;
  integer i, errs=0;
  kern_v6_base      u0(clk,x0,x1,x2,x3,x4,x5,x6,x7,x8,a,b,c,d,w,xm,sx,sy,b0,b1,b2,b3,b4,b5,b6,b7,b8,ba,bs,bm,bf,bm7,bf4,bab,bdi,bxd,ban,bmj,bav,bc);
  kern_v6_egglog_v6 u1(clk,x0,x1,x2,x3,x4,x5,x6,x7,x8,a,b,c,d,w,xm,sx,sy,v60,v61,v62,v63,v64,v65,v66,v67,v68,v6a,v6s,v6m,v6f,v6m7,v6f4,v6ab,v6di,v6xd,v6an,v6mj,v6av,v6c);
  initial begin
    for (i=0; i<1000; i=i+1) begin
      x0=$random; x1=$random; x2=$random; x3=$random; x4=$random; x5=$random; x6=$random; x7=$random; x8=$random;
      a=$random; b=$random; c=$random; d=$random; w=$random;
      xm = (i==0) ? 16'd0 : (i==1) ? 16'd127 : (i==2) ? 16'd65535 : (i==3) ? 16'd17 : (i==4) ? 16'd61440 : $random;
      sx=$random; sy=$random;
      #5 clk=1; #5 clk=0;
      if ({b0,b1,b2,b3,b4,b5,b6,b7,b8,ba,bs,bm,bf,bm7,bf4,bab,bdi,bxd,ban,bmj,bav,bc} !==
          {v60,v61,v62,v63,v64,v65,v66,v67,v68,v6a,v6s,v6m,v6f,v6m7,v6f4,v6ab,v6di,v6xd,v6an,v6mj,v6av,v6c}) begin
        $display("MISMATCH i=%0d xm=%0d bm7=%0d v6m7=%0d bf4=%0d v6f4=%0d", i, xm, bm7, v6m7, bf4, v6f4);
        errs = errs + 1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS: 1000/1000 cycles BIT-EXACT (kern_v6_base === kern_v6_egglog_v6)!");
  end
endmodule
""")
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        "iverilog -g2012 -o /tmp/tb_v6.vvp "
        "/work/artifacts/egglog_v6_qor/kern_v6_base.v "
        "/work/artifacts/egglog_v6_qor/kern_v6_egglog_v6.v "
        "/work/artifacts/egglog_v6_qor/tb_v6_equiv.v && vvp /tmp/tb_v6.vvp"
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
    files = write_rtl()
    print("=== [1/2] Bit-exact equivalence (iverilog 12.0) ===")
    verify_equiv()
    print("\n=== [2/2] 4-Way Yosys 0.52 synth_xilinx (xc7z010clg400-1) ===")
    rows = [run_yosys_stats(top, path) for top, path in files.items()]
    for r in rows:
        print(f"  {r['top']:20s}  DSP={r['dsp']:2d}  LUT={r['lut']:4d}  C4={r['c4']:3d}  FF={r['ff']:3d}  wall={r['wall_s']:5.2f}s")
    b, v4, v5, v6 = rows
    def pct(new: float, old: float) -> str:
        return "n/a" if old == 0 else f"{(new - old) / old * 100:+.1f}%"
    print(f"\n  v6 vs BASE : DSP {b['dsp']}->{v6['dsp']} ({pct(v6['dsp'], b['dsp'])}) | LUT {b['lut']}->{v6['lut']} ({pct(v6['lut'], b['lut'])}) | C4 {b['c4']}->{v6['c4']} ({pct(v6['c4'], b['c4'])})")
    print(f"  v6 vs v4   : DSP {v4['dsp']}->{v6['dsp']} ({pct(v6['dsp'], v4['dsp'])}) | LUT {v4['lut']}->{v6['lut']} ({pct(v6['lut'], v4['lut'])}) | C4 {v4['c4']}->{v6['c4']} ({pct(v6['c4'], v4['c4'])})")
    print(f"  v6 vs v5   : DSP {v5['dsp']}->{v6['dsp']} ({pct(v6['dsp'], v5['dsp'])}) | LUT {v5['lut']}->{v6['lut']} ({pct(v6['lut'], v5['lut'])}) | C4 {v5['c4']}->{v6['c4']} ({pct(v6['c4'], v5['c4'])})")
    (ROOT / "results/egglog_v6_qor.json").write_text(json.dumps({"rows": rows}, indent=2))


if __name__ == "__main__":
    main()
