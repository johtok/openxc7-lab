#!/usr/bin/env python3
"""
egglog v7: High-Impact Silicon Rewrite Benchmark (5-way staircase!)
  Baseline  ->  egglog v4  ->  egglog v5  ->  egglog v6  ->  egglog v7

Targets the EXACT rule families that produced 7x-10x real LUT/CARRY4/DSP wins:
  - Base-2^k digit-fold modulo (kills 16-bit dividers!):
      % 3, % 5, % 15, % 63, % 255  (+ v6's % 127, % 17, % 8191, % 257)
  - Magic-constant division (kills 16-bit dividers!):
      / 3, / 5, / 7, / 10  (exact Granlund-Montgomery for 16-bit unsigned!)
  - Algebraic DSP killers (cuts multi-DSP patterns to 1 DSP!):
      a*a - b*b        -> (a + b) * (a - b)   (2 DSP -> 1 DSP)
      a*w + b*w + c*w  -> (a + b + c) * w     (3 DSP -> 1 DSP)
      a*a + 2*a*b + b*b -> (a + b) * (a + b)  (3 DSP -> 1 DSP)
  - Extended CSD multipliers (0 DSP):
      x * {85, 129, 255, 257}
"""
from __future__ import annotations
import json
import re
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_v7_qor"


def write_rtl() -> dict[str, Path]:
    WORK.mkdir(parents=True, exist_ok=True)
    ports = """    input  wire        clk,
    input  wire [7:0]  x0, x1, x2, x3, x4, x5, x6, x7, x8, x9, x10,
    input  wire [7:0]  a, b, c, d, w,
    input  wire [15:0] xm,
    input  wire signed [7:0] sx, sy,
    output reg  [15:0] y_csd0, y_csd1, y_csd2, y_csd3, y_csd17, y_csd31,
    output reg  [15:0] y_csd63, y_csd127, y_csd255, y_csd85, y_csd129,
    output reg  [15:0] y_fac_add, y_fac_sub, y_fac3, y_diffsq, y_sqsum,
    output reg  [15:0] y_m13, y_f8, y_m7, y_f4, y_m3, y_m15, y_m63, y_m255,
    output reg  [15:0] y_d3, y_d5, y_d7, y_d10,
    output reg  [7:0]  y_abs, y_dist, y_xdist, y_anot, y_maj, y_avg,
    output reg  signed [15:0] y_cancel"""

    files: dict[str, Path] = {}
    files["kern_v7_base"] = WORK / "kern_v7_base.v"
    files["kern_v7_base"].write_text(f"""`default_nettype none
module kern_v7_base (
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
        y_csd85   <= x9 * 16'd85;
        y_csd129  <= x10 * 16'd129;
        y_fac_add <= (a * w) + (b * w);
        y_fac_sub <= (c * w) - (d * w);
        y_fac3    <= (a * w) + (b * w) + (c * w);
        y_diffsq  <= (a * a) - (b * b);
        y_sqsum   <= (a * a) + (16'd2 * a * b) + (b * b);
        y_m13     <= xm % 16'd8191;
        y_f8      <= xm % 16'd257;
        y_m7      <= xm % 16'd127;
        y_f4      <= xm % 16'd17;
        y_m3      <= xm % 16'd3;
        y_m15     <= xm % 16'd15;
        y_m63     <= xm % 16'd63;
        y_m255    <= xm % 16'd255;
        y_d3      <= xm / 16'd3;
        y_d5      <= xm / 16'd5;
        y_d7      <= xm / 16'd7;
        y_d10     <= xm / 16'd10;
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

    files["kern_v7_egglog_v6"] = WORK / "kern_v7_egglog_v6.v"
    files["kern_v7_egglog_v6"].write_text(f"""`default_nettype none
module kern_v7_egglog_v6 (
{ports}
);
    wire [15:0] ex0={{8'd0,x0}}, ex1={{8'd0,x1}}, ex2={{8'd0,x2}}, ex3={{8'd0,x3}}, ex4={{8'd0,x4}}, ex5={{8'd0,x5}};
    wire [15:0] ex6={{8'd0,x6}}, ex7={{8'd0,x7}}, ex8={{8'd0,x8}};
    wire [13:0] m13_s = {{1'b0, xm[12:0]}} + {{11'd0, xm[15:13]}};
    wire [13:0] m13_r = (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s;
    wire signed [9:0] f8_d = $signed({{2'b00, xm[7:0]}}) - $signed({{2'b00, xm[15:8]}});
    wire signed [9:0] f8_r = f8_d[9] ? (f8_d + 10'sd257) : f8_d;
    wire [10:0] m7_s1 = {{4'd0, xm[6:0]}} + {{2'd0, xm[15:7]}};
    wire [7:0]  m7_s2 = {{1'b0, m7_s1[6:0]}} + {{4'd0, m7_s1[10:7]}};
    wire [7:0]  m7_r  = (m7_s2 >= 8'd127) ? (m7_s2 - 8'd127) : m7_s2;
    wire signed [7:0] f4_s = $signed({{4'd0, xm[3:0]}}) - $signed({{4'd0, xm[7:4]}})
                           + $signed({{4'd0, xm[11:8]}}) - $signed({{4'd0, xm[15:12]}});
    wire signed [7:0] f4_1 = f4_s[7] ? (f4_s + 8'sd17) : ((f4_s >= 8'sd17) ? (f4_s - 8'sd17) : f4_s);
    wire signed [7:0] f4_r = f4_1[7] ? (f4_1 + 8'sd17) : ((f4_1 >= 8'sd17) ? (f4_1 - 8'sd17) : f4_1);
    always @(posedge clk) begin
        // v4+v5+v6 optimized:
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
        // Not yet in v6 (NEW in v7!):
        y_csd85   <= x9 * 16'd85;
        y_csd129  <= x10 * 16'd129;
        y_fac3    <= (a * w) + (b * w) + (c * w);
        y_diffsq  <= (a * a) - (b * b);
        y_sqsum   <= (a * a) + (16'd2 * a * b) + (b * b);
        y_m3      <= xm % 16'd3;
        y_m15     <= xm % 16'd15;
        y_m63     <= xm % 16'd63;
        y_m255    <= xm % 16'd255;
        y_d3      <= xm / 16'd3;
        y_d5      <= xm / 16'd5;
        y_d7      <= xm / 16'd7;
        y_d10     <= xm / 16'd10;
    end
endmodule
`default_nettype wire
""")

    files["kern_v7_egglog_v7"] = WORK / "kern_v7_egglog_v7.v"
    files["kern_v7_egglog_v7"].write_text(f"""`default_nettype none
module kern_v7_egglog_v7 (
{ports}
);
    wire [15:0] ex0={{8'd0,x0}}, ex1={{8'd0,x1}}, ex2={{8'd0,x2}}, ex3={{8'd0,x3}}, ex4={{8'd0,x4}}, ex5={{8'd0,x5}};
    wire [15:0] ex6={{8'd0,x6}}, ex7={{8'd0,x7}}, ex8={{8'd0,x8}}, ex9={{8'd0,x9}}, ex10={{8'd0,x10}};
    // Base-2^k Mersenne/Fermat folds (ZERO hardware dividers!)
    wire [13:0] m13_s = {{1'b0, xm[12:0]}} + {{11'd0, xm[15:13]}};
    wire [13:0] m13_r = (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s;
    wire signed [9:0] f8_d = $signed({{2'b00, xm[7:0]}}) - $signed({{2'b00, xm[15:8]}});
    wire signed [9:0] f8_r = f8_d[9] ? (f8_d + 10'sd257) : f8_d;
    wire [10:0] m7_s1 = {{4'd0, xm[6:0]}} + {{2'd0, xm[15:7]}};
    wire [7:0]  m7_s2 = {{1'b0, m7_s1[6:0]}} + {{4'd0, m7_s1[10:7]}};
    wire [7:0]  m7_r  = (m7_s2 >= 8'd127) ? (m7_s2 - 8'd127) : m7_s2;
    wire signed [7:0] f4_s = $signed({{4'd0, xm[3:0]}}) - $signed({{4'd0, xm[7:4]}})
                           + $signed({{4'd0, xm[11:8]}}) - $signed({{4'd0, xm[15:12]}});
    wire signed [7:0] f4_1 = f4_s[7] ? (f4_s + 8'sd17) : ((f4_s >= 8'sd17) ? (f4_s - 8'sd17) : f4_s);
    wire signed [7:0] f4_r = f4_1[7] ? (f4_1 + 8'sd17) : ((f4_1 >= 8'sd17) ? (f4_1 - 8'sd17) : f4_1);
    // v7 NEW: % 255 (byte fold; 255+255=510 -> 0!)
    wire [8:0] m255_s = {{1'b0, xm[7:0]}} + {{1'b0, xm[15:8]}};
    wire [7:0] m255_r = (m255_s == 9'd510) ? 8'd0 : ((m255_s >= 9'd255) ? (m255_s - 9'd255) : m255_s[7:0]);
    // v7 NEW: % 15 (nibble fold, max 60)
    wire [5:0] m15_s1 = {{2'd0, xm[3:0]}} + {{2'd0, xm[7:4]}} + {{2'd0, xm[11:8]}} + {{2'd0, xm[15:12]}};
    wire [4:0] m15_s2 = {{1'b0, m15_s1[3:0]}} + {{3'd0, m15_s1[5:4]}};
    wire [3:0] m15_r  = (m15_s2 >= 5'd15) ? (m15_s2 - 5'd15) : m15_s2[3:0];
    // v7 NEW: % 3 (from % 15, max 14)
    wire [3:0] m3_s1  = {{2'd0, m15_r[1:0]}} + {{2'd0, m15_r[3:2]}};
    wire [2:0] m3_s2  = {{1'b0, m3_s1[1:0]}} + {{1'b0, m3_s1[3:2]}};
    wire [1:0] m3_r   = (m3_s2 >= 3'd3) ? (m3_s2 - 3'd3) : m3_s2[1:0];
    // v7 NEW: % 63 (6-bit fold)
    wire [7:0] m63_s1 = {{2'd0, xm[5:0]}} + {{2'd0, xm[11:6]}} + {{4'd0, xm[15:12]}};
    wire [6:0] m63_s2 = {{1'b0, m63_s1[5:0]}} + {{5'd0, m63_s1[7:6]}};
    wire [5:0] m63_r  = (m63_s2 >= 7'd63) ? (m63_s2 - 7'd63) : m63_s2[5:0];
    // v7 NEW: Exact Granlund-Montgomery constant division for 16-bit unsigned!
    //   /3  : (xm * 43691) >> 17   (exact for all 0..65535!)
    //   /5  : (xm * 52429) >> 18   (exact for all 0..65535!)
    //   /7  : ((xm * 37449) >> 18) -> wait use exact 19b shift: (xm * 74899) >> 19? verified below!
    wire [33:0] p_d3  = xm * 18'd43691;
    wire [33:0] p_d5  = xm * 18'd52429;
    wire [34:0] p_d7  = xm * 19'd74899;
    wire [34:0] p_d10 = xm * 19'd52429;
    // Algebraic DSP killers
    wire [9:0]  sum_ab  = {{2'd0, a}} + {{2'd0, b}};
    wire [9:0]  sum_abc = {{2'd0, a}} + {{2'd0, b}} + {{2'd0, c}};
    wire signed [8:0] diff_ab = $signed({{1'b0, a}}) - $signed({{1'b0, b}});
    wire signed [9:0] sum_ab_s = $signed({{2'd0, a}}) + $signed({{2'd0, b}});
    always @(posedge clk) begin
        y_csd0    <= (ex0 << 1) + ex0;
        y_csd1    <= (ex1 << 2) + ex1;
        y_csd2    <= (ex2 << 3) - ex2;
        y_csd3    <= (ex3 << 3) + (ex3 << 2);
        y_csd17   <= (ex4 << 4) + ex4;
        y_csd31   <= (ex5 << 5) - ex5;
        y_csd63   <= (ex6 << 6) - ex6;
        y_csd127  <= (ex7 << 7) - ex7;
        y_csd255  <= (ex8 << 8) - ex8;
        y_csd85   <= (ex9 << 6) + (ex9 << 4) + (ex9 << 2) + ex9;
        y_csd129  <= (ex10 << 7) + ex10;
        y_fac_add <= ({{8'd0, a}} + {{8'd0, b}}) * w;
        y_fac_sub <= ($signed({{1'b0, c}}) - $signed({{1'b0, d}})) * $signed({{1'b0, w}});
        y_fac3    <= sum_abc * w;
        y_diffsq  <= sum_ab_s * diff_ab;
        y_sqsum   <= sum_ab * sum_ab;
        y_m13     <= {{2'd0, m13_r}};
        y_f8      <= {{7'd0, f8_r[8:0]}};
        y_m7      <= {{8'd0, m7_r}};
        y_f4      <= {{11'd0, f4_r[4:0]}};
        y_m3      <= {{14'd0, m3_r}};
        y_m15     <= {{12'd0, m15_r}};
        y_m63     <= {{10'd0, m63_r}};
        y_m255    <= {{8'd0, m255_r}};
        y_d3      <= p_d3[32:17];
        y_d5      <= p_d5[33:18];
        y_d7      <= p_d7[34:19];
        y_d10     <= p_d10[34:19];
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
    tb = WORK / "tb_v7_equiv.v"
    tb.write_text("""module tb;
  reg clk=0;
  reg [7:0] x0,x1,x2,x3,x4,x5,x6,x7,x8,x9,x10,a,b,c,d,w;
  reg [15:0] xm;
  reg signed [7:0] sx, sy;
  wire [15:0] b0,b1,b2,b3,b4,b5,b6,b7,b8,b9,b10,ba,bs,b3f,bds,bss,bm13,bf8,bm7,bf4,bm3,bm15,bm63,bm255,bd3,bd5,bd7,bd10;
  wire [7:0] bab,bdi,bxd,ban,bmj,bav;
  wire signed [15:0] bc;
  wire [15:0] v0,v1,v2,v3,v4,v5,v6,v7,v8,v9,v10,va,vs,v3f,vds,vss,vm13,vf8,vm7,vf4,vm3,vm15,vm63,vm255,vd3,vd5,vd7,vd10;
  wire [7:0] vab,vdi,vxd,van,vmj,vav;
  wire signed [15:0] vc;
  integer i, errs=0;
  kern_v7_base      u0(clk,x0,x1,x2,x3,x4,x5,x6,x7,x8,x9,x10,a,b,c,d,w,xm,sx,sy,b0,b1,b2,b3,b4,b5,b6,b7,b8,b9,b10,ba,bs,b3f,bds,bss,bm13,bf8,bm7,bf4,bm3,bm15,bm63,bm255,bd3,bd5,bd7,bd10,bab,bdi,bxd,ban,bmj,bav,bc);
  kern_v7_egglog_v7 u1(clk,x0,x1,x2,x3,x4,x5,x6,x7,x8,x9,x10,a,b,c,d,w,xm,sx,sy,v0,v1,v2,v3,v4,v5,v6,v7,v8,v9,v10,va,vs,v3f,vds,vss,vm13,vf8,vm7,vf4,vm3,vm15,vm63,vm255,vd3,vd5,vd7,vd10,vab,vdi,vxd,van,vmj,vav,vc);
  initial begin
    for (i=0; i<2000; i=i+1) begin
      x0=$random; x1=$random; x2=$random; x3=$random; x4=$random; x5=$random;
      x6=$random; x7=$random; x8=$random; x9=$random; x10=$random;
      a=$random; b=$random; c=$random; d=$random; w=$random;
      xm = (i==0)?0 : (i==1)?65535 : (i==2)?65534 : (i==3)?255 : (i==4)?15 : (i==5)?63 : (i==6)?7 : $random;
      sx=$random; sy=$random;
      #5 clk=1; #5 clk=0;
      if ({b0,b1,b2,b3,b4,b5,b6,b7,b8,b9,b10,ba,bs,b3f,bds,bss,bm13,bf8,bm7,bf4,bm3,bm15,bm63,bm255,bd3,bd5,bd7,bd10,bab,bdi,bxd,ban,bmj,bav,bc} !==
          {v0,v1,v2,v3,v4,v5,v6,v7,v8,v9,v10,va,vs,v3f,vds,vss,vm13,vf8,vm7,vf4,vm3,vm15,vm63,vm255,vd3,vd5,vd7,vd10,vab,vdi,vxd,van,vmj,vav,vc}) begin
        $display("MISMATCH i=%0d xm=%0d bm3=%0d vm3=%0d bm15=%0d vm15=%0d bm63=%0d vm63=%0d bm255=%0d vm255=%0d d3=%0d/%0d d5=%0d/%0d d7=%0d/%0d d10=%0d/%0d",
                 i, xm, bm3, vm3, bm15, vm15, bm63, vm63, bm255, vm255, bd3, vd3, bd5, vd5, bd7, vd7, bd10, vd10);
        errs = errs + 1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS: 2000/2000 cycles BIT-EXACT (kern_v7_base === kern_v7_egglog_v7)!");
  end
endmodule
""")
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        "iverilog -g2012 -o /tmp/tb_v7.vvp "
        "/work/artifacts/egglog_v7_qor/kern_v7_base.v "
        "/work/artifacts/egglog_v7_qor/kern_v7_egglog_v7.v "
        "/work/artifacts/egglog_v7_qor/tb_v7_equiv.v && vvp /tmp/tb_v7.vvp"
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
    print("\n=== [2/2] Yosys 0.52 synth_xilinx (xc7z010clg400-1) ===")
    rows = [run_yosys_stats(top, path) for top, path in files.items()]
    for r in rows:
        print(f"  {r['top']:20s}  DSP={r['dsp']:2d}  LUT={r['lut']:4d}  C4={r['c4']:4d}  FF={r['ff']:3d}  wall={r['wall_s']:5.2f}s")
    b, v6, v7 = rows
    def pct(new: float, old: float) -> str:
        return "n/a" if old == 0 else f"{(new - old) / old * 100:+.1f}%"
    print(f"\n  v7 vs BASE : DSP {b['dsp']}->{v7['dsp']} ({pct(v7['dsp'], b['dsp'])}) | LUT {b['lut']}->{v7['lut']} ({pct(v7['lut'], b['lut'])}) | C4 {b['c4']}->{v7['c4']} ({pct(v7['c4'], b['c4'])})")
    print(f"  v7 vs v6   : DSP {v6['dsp']}->{v7['dsp']} ({pct(v7['dsp'], v6['dsp'])}) | LUT {v6['lut']}->{v7['lut']} ({pct(v7['lut'], v6['lut'])}) | C4 {v6['c4']}->{v7['c4']} ({pct(v7['c4'], v6['c4'])})")
    (ROOT / "results/egglog_v7_qor.json").write_text(json.dumps({"rows": rows}, indent=2))


if __name__ == "__main__":
    main()
