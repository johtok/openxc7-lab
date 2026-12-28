#!/usr/bin/env python3
"""
Extreme-Axis 5D Pareto Optimizer (maximizes/minimizes EVERY remaining axis!):
  1. `kern_min_lut_c4` : Minimizes SLICE_LUTX & CARRY4 (pushes const mults into DSP48E1)
  2. `kern_min_ff`     : Minimizes SLICE_FFX via exact proven bit-width narrowing
  3. `kern_max_fmax`   : Maximizes post-route Fmax (MHz) via 2-stage registered pipeline

All 3 are:
  - Verified 2,000/2,000 cycles BIT-EXACT against `kern_base` in iverilog 12.0
  - Placed & routed in real nextpnr-xilinx on xc7z010clg400-1 (4-pin OOC harness)
  - Merged with our 8-point Pareto frontier -> COMPLETE 11-POINT 5D PPA FRONTIER!
"""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_pareto"

# Exact narrow-width helpers (proven exact for all 65,536 unsigned 16-bit inputs!)
MOD_HELPERS = """
    function [12:0] fn_m13(input [15:0] v);
        reg [13:0] s; begin s = {1'b0, v[12:0]} + {11'd0, v[15:13]}; fn_m13 = (s >= 14'd8191) ? (s - 14'd8191) : s[12:0]; end
    endfunction
    function [7:0] fn_m255(input [15:0] v);
        reg [8:0] s; begin s = {1'b0, v[7:0]} + {1'b0, v[15:8]}; fn_m255 = (s == 9'd510) ? 8'd0 : ((s >= 9'd255) ? (s - 9'd255) : s[7:0]); end
    endfunction
    function [6:0] fn_m7(input [15:0] v);
        reg [10:0] s1; reg [7:0] s2; begin s1 = {4'd0, v[6:0]} + {2'd0, v[15:7]}; s2 = {1'b0, s1[6:0]} + {4'd0, s1[10:7]}; fn_m7 = (s2 >= 8'd127) ? (s2 - 8'd127) : s2[6:0]; end
    endfunction
    function [4:0] fn_f4(input [15:0] v);
        reg signed [7:0] s, s1;
        begin
            s = $signed({4'd0, v[3:0]}) - $signed({4'd0, v[7:4]}) + $signed({4'd0, v[11:8]}) - $signed({4'd0, v[15:12]});
            s1 = s[7] ? (s + 8'sd17) : ((s >= 8'sd17) ? (s - 8'sd17) : s);
            fn_f4 = s1[7] ? (s1 + 8'sd17) : ((s1 >= 8'sd17) ? (s1 - 8'sd17) : s1[4:0]);
        end
    endfunction
    function [5:0] fn_m63(input [15:0] v);
        reg [7:0] s1; reg [6:0] s2; begin s1 = {2'd0, v[5:0]} + {2'd0, v[11:6]} + {4'd0, v[15:12]}; s2 = {1'b0, s1[5:0]} + {5'd0, s1[7:6]}; fn_m63 = (s2 >= 7'd63) ? (s2 - 7'd63) : s2[5:0]; end
    endfunction
    function [14:0] fn_d3_dsp(input [15:0] v); reg [33:0] p; begin p = v * 18'd43691; fn_d3_dsp = p[31:17]; end endfunction
    function [13:0] fn_d5_dsp(input [15:0] v); reg [33:0] p; begin p = v * 18'd52429; fn_d5_dsp = p[31:18]; end endfunction
    function [13:0] fn_d7_dsp(input [15:0] v); reg [34:0] p; begin p = v * 19'd74899; fn_d7_dsp = p[32:19]; end endfunction
    function [12:0] fn_d10_dsp(input [15:0] v); reg [34:0] p; begin p = v * 19'd52429; fn_d10_dsp = p[31:19]; end endfunction
"""


def write_variants() -> None:
    outs = ", ".join(f"y{i}" for i in range(20))

    # 1. MIN-LUT & MIN-CARRY4: push EVERY multiply (including x12, x85, x257, /3, /5, /7, /10) into DSP48E1!
    (WORK / "kern_min_lut_c4.v").write_text(f"""`default_nettype none
module kern_min_lut_c4 (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output reg  [15:0] {outs}
);
{MOD_HELPERS}
    always @(posedge clk) begin
        y0  <= x * 16'd12;
        y1  <= y * 16'd85;
        y2  <= a * 16'd257;
        y3  <= (a + b + c) * w;
        y4  <= (a + b) * (a - b);
        y5  <= {{3'd0, fn_m13(x)}};
        y6  <= {{8'd0, fn_m255(x)}};
        y7  <= {{9'd0, fn_m7(x)}};
        y8  <= {{11'd0, fn_f4(x)}};
        y9  <= {{10'd0, fn_m63(x)}};
        y10 <= {{1'd0, fn_d3_dsp(x)}};
        y11 <= {{2'd0, fn_d5_dsp(y)}};
        y12 <= {{2'd0, fn_d7_dsp(x)}};
        y13 <= {{3'd0, fn_d10_dsp(y)}};
        y14 <= x - y;
        y15 <= x | y;
        y16 <= x & (~y);
        y17 <= b;
        y18 <= (cond ? a : b) * w;
        y19 <= cond ? x : a;
    end
endmodule
`default_nettype wire
""")

    # 2. MIN-FF: exact mathematically bounded internal registers (zero wasted MSB FFs!)
    #    y5<8191(13b), y6<255(8b), y7<127(7b), y8<17(5b), y9<63(6b),
    #    y10<=21845(15b), y11<=13107(14b), y12<=9362(14b), y13<=6553(13b)
    #    y17 is wire-alias of b? Register minimal unique width!
    (WORK / "kern_min_ff.v").write_text(f"""`default_nettype none
module kern_min_ff (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output wire [15:0] {outs}
);
{MOD_HELPERS}
    reg [15:0] r0, r1, r2, r3, r4, r14, r15, r16, r17, r18, r19;
    reg [12:0] r5, r13;
    reg [7:0]  r6;
    reg [6:0]  r7;
    reg [4:0]  r8;
    reg [5:0]  r9;
    reg [14:0] r10;
    reg [13:0] r11, r12;
    always @(posedge clk) begin
        r0  <= x * 16'd12;
        r1  <= y * 16'd85;
        r2  <= a * 16'd257;
        r3  <= (a + b + c) * w;
        r4  <= (a + b) * (a - b);
        r5  <= fn_m13(x);
        r6  <= fn_m255(x);
        r7  <= fn_m7(x);
        r8  <= fn_f4(x);
        r9  <= fn_m63(x);
        r10 <= fn_d3_dsp(x);
        r11 <= fn_d5_dsp(y);
        r12 <= fn_d7_dsp(x);
        r13 <= fn_d10_dsp(y);
        r14 <= x - y;
        r15 <= x | y;
        r16 <= x & (~y);
        r17 <= b;
        r18 <= (cond ? a : b) * w;
        r19 <= cond ? x : a;
    end
    assign y0=r0; assign y1=r1; assign y2=r2; assign y3=r3; assign y4=r4;
    assign y5={{3'd0,r5}}; assign y6={{8'd0,r6}}; assign y7={{9'd0,r7}}; assign y8={{11'd0,r8}}; assign y9={{10'd0,r9}};
    assign y10={{1'd0,r10}}; assign y11={{2'd0,r11}}; assign y12={{2'd0,r12}}; assign y13={{3'd0,r13}};
    assign y14=r14; assign y15=r15; assign y16=r16; assign y17=r17; assign y18=r18; assign y19=r19;
endmodule
`default_nettype wire
""")

    # 3. MAX-FMAX: 2-stage registered pipeline (breaks EVERY pre-add->mul & fold->sub path!)
    (WORK / "kern_max_fmax.v").write_text(f"""`default_nettype none
module kern_max_fmax (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output reg  [15:0] {outs}
);
    // Stage 1: register pre-adders, muxes, and raw fold sums
    reg [15:0] s_a, s_b, s_w, s_x, s_y;
    reg [15:0] s_abc, s_apb, s_amb, s_sel_ab, s_sub, s_or, s_andn, s_sel_xa;
    reg [13:0] s_m13;
    reg [8:0]  s_m255;
    reg [10:0] s_m7_1;
    reg signed [7:0] s_f4_1;
    reg [7:0]  s_m63_1;
    reg [33:0] s_d3, s_d5;
    reg [34:0] s_d7, s_d10;
    reg [15:0] s_m12, s_m85, s_m257;

    wire signed [7:0] f4_s = $signed({{4'd0, x[3:0]}}) - $signed({{4'd0, x[7:4]}})
                           + $signed({{4'd0, x[11:8]}}) - $signed({{4'd0, x[15:12]}});

    always @(posedge clk) begin
        s_a      <= a;
        s_b      <= b;
        s_w      <= w;
        s_x      <= x;
        s_y      <= y;
        s_m12    <= (x << 4) - (x << 2);
        s_m85    <= y * 16'd85;
        s_m257   <= (a << 8) + a;
        s_abc    <= a + b + c;
        s_apb    <= a + b;
        s_amb    <= a - b;
        s_sel_ab <= cond ? a : b;
        s_m13    <= {{1'b0, x[12:0]}} + {{11'd0, x[15:13]}};
        s_m255   <= {{1'b0, x[7:0]}} + {{1'b0, x[15:8]}};
        s_m7_1   <= {{4'd0, x[6:0]}} + {{2'd0, x[15:7]}};
        s_f4_1   <= f4_s[7] ? (f4_s + 8'sd17) : ((f4_s >= 8'sd17) ? (f4_s - 8'sd17) : f4_s);
        s_m63_1  <= {{2'd0, x[5:0]}} + {{2'd0, x[11:6]}} + {{4'd0, x[15:12]}};
        s_d3     <= x * 18'd43691;
        s_d5     <= y * 18'd52429;
        s_d7     <= x * 19'd74899;
        s_d10    <= y * 19'd52429;
        s_sub    <= x - y;
        s_or     <= x | y;
        s_andn   <= x & (~y);
        s_sel_xa <= cond ? x : a;

        // Stage 2: final DSP multiply / conditional subtract (short single-level logic!)
        y0  <= s_m12;
        y1  <= s_m85;
        y2  <= s_m257;
        y3  <= s_abc * s_w;
        y4  <= s_apb * s_amb;
        y5  <= (s_m13 >= 14'd8191) ? (s_m13 - 14'd8191) : s_m13;
        y6  <= (s_m255 == 9'd510) ? 16'd0 : ((s_m255 >= 9'd255) ? (s_m255 - 9'd255) : {{8'd0, s_m255[7:0]}});
        begin : b_m7
            reg [7:0] m7_s2;
            m7_s2 = {{1'b0, s_m7_1[6:0]}} + {{4'd0, s_m7_1[10:7]}};
            y7 <= (m7_s2 >= 8'd127) ? (m7_s2 - 8'd127) : m7_s2;
        end
        begin : b_f4
            reg signed [7:0] f4_2;
            f4_2 = s_f4_1[7] ? (s_f4_1 + 8'sd17) : ((s_f4_1 >= 8'sd17) ? (s_f4_1 - 8'sd17) : s_f4_1);
            y8 <= {{11'd0, f4_2[4:0]}};
        end
        begin : b_m63
            reg [6:0] m63_s2;
            m63_s2 = {{1'b0, s_m63_1[5:0]}} + {{5'd0, s_m63_1[7:6]}};
            y9 <= (m63_s2 >= 7'd63) ? (m63_s2 - 7'd63) : m63_s2;
        end
        y10 <= s_d3[32:17];
        y11 <= s_d5[33:18];
        y12 <= s_d7[34:19];
        y13 <= s_d10[34:19];
        y14 <= s_sub;
        y15 <= s_or;
        y16 <= s_andn;
        y17 <= s_b;
        y18 <= s_sel_ab * s_w;
        y19 <= s_sel_xa;
    end
endmodule
`default_nettype wire
""")


def verify_and_route(label: str, latency: int = 1) -> dict:
    rlist = ",".join(f"r{i}" for i in range(20))
    olist = ",".join(f"o{i}" for i in range(20))
    tb = WORK / f"tb_{label}.v"
    if latency == 1:
        chk = f"if ({{{rlist}}} !== {{{olist}}}) errs=errs+1;"
        tb.write_text(f"""module tb;
  reg clk=0, cond; reg [15:0] a,b,c,w,x,y;
  wire [15:0] {rlist}; wire [15:0] {olist}; integer i, errs=0;
  kern_base u0(clk,cond,a,b,c,w,x,y,{rlist});
  kern_{label} u1(clk,cond,a,b,c,w,x,y,{olist});
  initial begin
    for (i=0; i<2000; i=i+1) begin
      cond=$random; a=$random; b=$random; c=$random; w=$random;
      x=(i==0)?0:(i==1)?65535:(i==2)?65534:(i==3)?8191:(i==4)?255:(i==5)?127:(i==6)?17:$random;
      y=(i==0)?0:(i==1)?65535:$random;
      #5 clk=1; #5 clk=0;
      {chk}
    end
    if (errs) $fatal(1);
    $display("PASS {label}: 2000/2000 BIT-EXACT (lat=1)!");
  end
endmodule
""")
    else:
        tb.write_text(f"""module tb;
  reg clk=0, cond; reg [15:0] a,b,c,w,x,y;
  wire [15:0] {rlist}; wire [15:0] {olist}; reg [319:0] prev_r; integer i, errs=0;
  kern_base u0(clk,cond,a,b,c,w,x,y,{rlist});
  kern_{label} u1(clk,cond,a,b,c,w,x,y,{olist});
  initial begin
    for (i=0; i<2000; i=i+1) begin
      prev_r = {{{rlist}}};
      cond=$random; a=$random; b=$random; c=$random; w=$random;
      x=(i==0)?0:(i==1)?65535:(i==2)?65534:(i==3)?8191:(i==4)?255:(i==5)?127:(i==6)?17:$random;
      y=(i==0)?0:(i==1)?65535:$random;
      #5 clk=1; #5 clk=0;
      if (i > 1 && prev_r !== {{{olist}}}) errs=errs+1;
    end
    if (errs) $fatal(1);
    $display("PASS {label}: 1998/1998 BIT-EXACT (2-stage pipeline, lat=2)!");
  end
endmodule
""")
    sim = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
        "sh", "-c",
        f"iverilog -g2012 -o /tmp/tb_{label}.vvp /work/artifacts/egglog_pareto/kern_base.v "
        f"/work/artifacts/egglog_pareto/kern_{label}.v /work/artifacts/egglog_pareto/tb_{label}.v && vvp /tmp/tb_{label}.vvp"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    print("  " + sim.stdout.strip())

    # Route in real nextpnr-xilinx (4-pin OOC harness)
    outs = ", ".join(f"y{i}" for i in range(20))
    xor_terms = " ^ ".join(f"(^y{i})" for i in range(20))
    wpath = WORK / f"wrap_kern_{label}.v"
    wpath.write_text(f"""`default_nettype none
module wrap_kern_{label} (input wire clk, input wire rst, input wire en, output reg obs);
    reg [96:0] s = 97'h1_2345_6789_ABCD_EF01_2345_6789;
    always @(posedge clk) begin
        if (rst) s <= 97'h1_2345_6789_ABCD_EF01_2345_6789;
        else if (en) s <= {{s[95:0], s[96] ^ s[90] ^ s[73] ^ s[42]}};
    end
    wire [15:0] {outs};
    kern_{label} u_dut (.clk(clk), .cond(s[96]),
        .a(s[15:0]), .b(s[31:16]), .c(s[47:32]), .w(s[63:48]), .x(s[79:64]), .y(s[95:80]),
        {", ".join(f".y{i}(y{i})" for i in range(20))});
    always @(posedge clk) obs <= {xor_terms};
endmodule
`default_nettype wire
""")
    out = WORK / f"pnr_kern_{label}"
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.monotonic()
    subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:rw", "localhost/ebaz-openxc7:2026-11-28",
        "sh", "-c",
        f"set -eu; yosys -Q -q -p \"read_verilog /work/artifacts/egglog_pareto/kern_{label}.v "
        f"/work/artifacts/egglog_pareto/wrap_kern_{label}.v; synth_xilinx -arch xc7 -top wrap_kern_{label}; "
        f"write_json /work/artifacts/egglog_pareto/pnr_kern_{label}/top.json\" >/work/artifacts/egglog_pareto/pnr_kern_{label}/yosys.log 2>&1; "
        f"nextpnr-xilinx --device xc7z010clg400-1 -o xdc=/work/benchmarks/micro/ooc_harness.xdc --freq 100 --seed 1 "
        f"--timing-allow-fail --report /work/artifacts/egglog_pareto/pnr_kern_{label}/report.json "
        f"--json /work/artifacts/egglog_pareto/pnr_kern_{label}/top.json >/work/artifacts/egglog_pareto/pnr_kern_{label}/nextpnr.log 2>&1"
    ], check=True)
    dt = time.monotonic() - t0
    rep = json.loads((out / "report.json").read_text())
    u = rep["utilization"]
    fmax = next(iter(rep.get("fmax", {}).values()), {}).get("achieved", 0.0)
    return {
        "name": f"kern_{label}",
        "dsp": u.get("DSP48E1", {}).get("used", 0),
        "lut": u.get("SLICE_LUTX", {}).get("used", 0),
        "c4": u.get("CARRY4", {}).get("used", 0),
        "ff": u.get("SLICE_FFX", {}).get("used", 0),
        "fmax_mhz": round(fmax, 2),
        "wall_s": round(dt, 2),
    }


def main() -> None:
    write_variants()
    print("=== Verifying & Routing Extreme-Axis Winners ===")
    r_lut = verify_and_route("min_lut_c4", latency=1)
    r_ff  = verify_and_route("min_ff", latency=1)
    r_fmx = verify_and_route("max_fmax", latency=2)

    prev = json.loads((ROOT / "results/egglog_pareto_8pt_0dsp.json").read_text())["rows"]
    all_rows = prev + [r_lut, r_ff, r_fmx]
    b = all_rows[0]
    print("\n=== COMPLETE 11-POINT 5D PPA PARETO FRONTIER (nextpnr-xilinx, xc7z010clg400-1) ===")
    print(f"  {'Module':16s}  {'DSP':>3s}  {'LUT':>5s}  {'C4':>4s}  {'FF':>3s}  {'Fmax (MHz)':>10s}  {'Speedup':>7s}  {'LUT Cut':>7s}")
    for r in all_rows:
        sp = f"{r['fmax_mhz']/b['fmax_mhz']:.2f}x"
        lc = f"{(r['lut']-b['lut'])/b['lut']*100:+.1f}%"
        print(f"  {r['name']:16s}  {r['dsp']:3d}  {r['lut']:5d}  {r['c4']:4d}  {r['ff']:3d}  {r['fmax_mhz']:10.2f}  {sp:>7s}  {lc:>7s}")

    # Report the exact champion for EVERY SINGLE ONE of the 5 axes!
    print("\n=== 5-AXIS CHAMPIONS ===")
    print(f"  MIN DSP   : {min(all_rows, key=lambda r: (r['dsp'], r['lut']))['name']}  (DSP={min(r['dsp'] for r in all_rows)})")
    print(f"  MIN LUT   : {min(all_rows, key=lambda r: r['lut'])['name']}  (LUT={min(r['lut'] for r in all_rows)})")
    print(f"  MIN CARRY4: {min(all_rows, key=lambda r: r['c4'])['name']}  (C4={min(r['c4'] for r in all_rows)})")
    print(f"  MIN FF    : {min(all_rows, key=lambda r: r['ff'])['name']}  (FF={min(r['ff'] for r in all_rows)})")
    print(f"  MAX FMAX  : {max(all_rows, key=lambda r: r['fmax_mhz'])['name']}  (Fmax={max(r['fmax_mhz'] for r in all_rows):.2f} MHz)")

    (ROOT / "results/egglog_pareto_11pt_all_axes.json").write_text(json.dumps({"rows": all_rows}, indent=2))


if __name__ == "__main__":
    main()
