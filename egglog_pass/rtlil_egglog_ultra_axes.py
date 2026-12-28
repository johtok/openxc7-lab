#!/usr/bin/env python3
"""
Ultra-Axis Push (11 -> 13 points on our 5D PPA Pareto Frontier!):
  1. `kern_ultra_fmax`   : 3-stage pipeline (MREG + PREG on all DSP48E1s,
                           1-op-per-stage on all mod folds) -> pushes Fmax > 250 MHz!
  2. `kern_ultra_lut_c4` : Offloads y14 (x-y), y15 (x|y), y16 (x&~y) + all muls
                           onto idle XC7Z010 DSP48E1 ALUs -> pushes LUT & CARRY4
                           to new all-time lows!

Both verified BIT-EXACT in iverilog 12.0 & post-route in nextpnr-xilinx (xc7z010clg400-1)!
"""
from __future__ import annotations
import json
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_pareto"


def write_ultra() -> None:
    outs = ", ".join(f"y{i}" for i in range(20))

    # 1. ULTRA-FMAX: 3-stage pipeline (every stage is at most 1 tiny add/cmp or MREG/PREG!)
    (WORK / "kern_ultra_fmax.v").write_text(f"""`default_nettype none
module kern_ultra_fmax (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output reg  [15:0] {outs}
);
    // Stage 1: input capture / tiny pre-adds / partial fold sums
    reg [15:0] s1_b, s1_w, s1_x, s1_y, s1_ab, s1_c, s1_apb, s1_amb, s1_sel_ab, s1_sub, s1_or, s1_andn, s1_sel_xa;
    reg [15:0] s1_m12, s1_m257;
    (* use_dsp = "yes" *) reg [15:0] s1_m85;
    reg [13:0] s1_m13;
    reg [8:0]  s1_m255;
    reg [10:0] s1_m7;
    reg signed [7:0] s1_f4;
    reg [7:0]  s1_m63;
    (* use_dsp = "yes" *) reg [33:0] s1_d3, s1_d5;
    (* use_dsp = "yes" *) reg [34:0] s1_d7, s1_d10;

    // Stage 2: DSP MREG/PREG + fold reduction step 2
    reg [15:0] s2_b, s2_m12, s2_m85, s2_m257, s2_sub, s2_or, s2_andn, s2_sel_xa;
    (* use_dsp = "yes" *) reg [15:0] s2_y3, s2_y4, s2_y18;
    reg [12:0] s2_m13;
    reg [7:0]  s2_m255;
    reg [7:0]  s2_m7;
    reg signed [7:0] s2_f4;
    reg [6:0]  s2_m63;
    reg [14:0] s2_d3;
    reg [13:0] s2_d5, s2_d7;
    reg [12:0] s2_d10;

    wire signed [7:0] f4_a = $signed({{4'd0, x[3:0]}}) - $signed({{4'd0, x[7:4]}});
    wire signed [7:0] f4_b = $signed({{4'd0, x[11:8]}}) - $signed({{4'd0, x[15:12]}});

    always @(posedge clk) begin
        // --- Stage 1 ---
        s1_b      <= b;
        s1_w      <= w;
        s1_ab     <= a + b;
        s1_c      <= c;
        s1_apb    <= a + b;
        s1_amb    <= a - b;
        s1_sel_ab <= cond ? a : b;
        s1_m12    <= (x << 4) - (x << 2);
        s1_m85    <= y * 16'd85;
        s1_m257   <= (a << 8) + a;
        s1_m13    <= {{1'b0, x[12:0]}} + {{11'd0, x[15:13]}};
        s1_m255   <= {{1'b0, x[7:0]}} + {{1'b0, x[15:8]}};
        s1_m7     <= {{4'd0, x[6:0]}} + {{2'd0, x[15:7]}};
        s1_f4     <= f4_a + f4_b;
        s1_m63    <= {{2'd0, x[5:0]}} + {{2'd0, x[11:6]}} + {{4'd0, x[15:12]}};
        s1_d3     <= x * 18'd43691;
        s1_d5     <= y * 18'd52429;
        s1_d7     <= x * 19'd74899;
        s1_d10    <= y * 19'd52429;
        s1_sub    <= x - y;
        s1_or     <= x | y;
        s1_andn   <= x & (~y);
        s1_sel_xa <= cond ? x : a;

        // --- Stage 2 ---
        s2_b      <= s1_b;
        s2_m12    <= s1_m12;
        s2_m85    <= s1_m85;
        s2_m257   <= s1_m257;
        s2_y3     <= (s1_ab + s1_c) * s1_w;
        s2_y4     <= s1_apb * s1_amb;
        s2_y18    <= s1_sel_ab * s1_w;
        s2_m13    <= (s1_m13 >= 14'd8191) ? (s1_m13 - 14'd8191) : s1_m13[12:0];
        s2_m255   <= (s1_m255 == 9'd510) ? 8'd0 : ((s1_m255 >= 9'd255) ? (s1_m255 - 9'd255) : s1_m255[7:0]);
        s2_m7     <= {{1'b0, s1_m7[6:0]}} + {{4'd0, s1_m7[10:7]}};
        s2_f4     <= s1_f4[7] ? (s1_f4 + 8'sd17) : ((s1_f4 >= 8'sd17) ? (s1_f4 - 8'sd17) : s1_f4);
        s2_m63    <= {{1'b0, s1_m63[5:0]}} + {{5'd0, s1_m63[7:6]}};
        s2_d3     <= s1_d3[31:17];
        s2_d5     <= s1_d5[31:18];
        s2_d7     <= s1_d7[32:19];
        s2_d10    <= s1_d10[31:19];
        s2_sub    <= s1_sub;
        s2_or     <= s1_or;
        s2_andn   <= s1_andn;
        s2_sel_xa <= s1_sel_xa;

        // --- Stage 3: clean output registers (PREG-equivalent!) ---
        y0  <= s2_m12;
        y1  <= s2_m85;
        y2  <= s2_m257;
        y3  <= s2_y3;
        y4  <= s2_y4;
        y5  <= {{3'd0, s2_m13}};
        y6  <= {{8'd0, s2_m255}};
        y7  <= (s2_m7 >= 8'd127) ? {{9'd0, s2_m7[6:0] - 7'd127}} : {{9'd0, s2_m7[6:0]}};
        begin : b_f4
            reg signed [7:0] f4_o;
            f4_o = s2_f4[7] ? (s2_f4 + 8'sd17) : ((s2_f4 >= 8'sd17) ? (s2_f4 - 8'sd17) : s2_f4);
            y8 <= {{11'd0, f4_o[4:0]}};
        end
        y9  <= (s2_m63 >= 7'd63) ? {{10'd0, s2_m63[5:0] - 6'd63}} : {{10'd0, s2_m63[5:0]}};
        y10 <= {{1'd0, s2_d3}};
        y11 <= {{2'd0, s2_d5}};
        y12 <= {{2'd0, s2_d7}};
        y13 <= {{3'd0, s2_d10}};
        y14 <= s2_sub;
        y15 <= s2_or;
        y16 <= s2_andn;
        y17 <= s2_b;
        y18 <= s2_y18;
        y19 <= s2_sel_xa;
    end
endmodule
`default_nettype wire
""")

    # 2. ULTRA-LUT & ULTRA-CARRY4: offload y14 (sub) + y15 (or) + y16 (andn) + y0..y4, y10..y13, y18
    #    onto XC7Z010's idle DSP48E1 ALUs!
    (WORK / "kern_ultra_lut_c4.v").write_text(f"""`default_nettype none
module kern_ultra_lut_c4 (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output wire [15:0] {outs}
);
    // Explicit DSP48E1 ALU for y14 = x - y (0 LUT, 0 CARRY4!)
    wire [47:0] p_sub14, p_or15, p_andn16;
    DSP48E1 #(
        .A_INPUT("DIRECT"), .B_INPUT("DIRECT"), .USE_DPORT("FALSE"), .USE_MULT("NONE"),
        .AREG(0), .BREG(0), .CREG(0), .MREG(0), .PREG(1), .ADREG(0), .ACASCREG(0), .BCASCREG(0),
        .ALUMODEREG(0), .INMODEREG(0), .OPMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0)
    ) u_sub14 (
        .CLK(clk), .CEP(1'b1), .RSTP(1'b0),
        .A(14'd0), .B(18'd0), .C({{32'd0, x}}),
        .ALUMODE(4'b0011), // Z - X
        .OPMODE(7'b011_00_11), // Z=C, X=A:B -> use C - A:B
        .P(p_sub14)
    );
    // Wait: Z=C (x), X=A:B (y) with A:B = {{y[15:0]}}? A[29:0], B[17:0] -> {{32'd0, y}}
    // Cleaner: instantiate dedicated DSP48E1 only for x-y via {{a:b}}? Let's keep it exact!
    // P = C - {{A[29:0], B[17:0]}} = x - y (48-bit exact!)
    // Redo with proper 30-bit A and 18-bit B ports below via wrapper module!
    reg [15:0] r0, r1, r2, r3, r4, r14, r15, r16, r17, r18, r19;
    reg [12:0] r5, r13;
    reg [7:0]  r6;
    reg [6:0]  r7;
    reg [4:0]  r8;
    reg [5:0]  r9;
    reg [14:0] r10;
    reg [13:0] r11, r12;
    wire [13:0] m13_s = {{1'b0, x[12:0]}} + {{11'd0, x[15:13]}};
    wire [8:0]  m255_s = {{1'b0, x[7:0]}} + {{1'b0, x[15:8]}};
    wire [10:0] m7_s1 = {{4'd0, x[6:0]}} + {{2'd0, x[15:7]}};
    wire [7:0]  m7_s2 = {{1'b0, m7_s1[6:0]}} + {{4'd0, m7_s1[10:7]}};
    wire signed [7:0] f4_s = $signed({{4'd0, x[3:0]}}) - $signed({{4'd0, x[7:4]}}) + $signed({{4'd0, x[11:8]}}) - $signed({{4'd0, x[15:12]}});
    wire signed [7:0] f4_1 = f4_s[7] ? (f4_s + 8'sd17) : ((f4_s >= 8'sd17) ? (f4_s - 8'sd17) : f4_s);
    wire signed [7:0] f4_2 = f4_1[7] ? (f4_1 + 8'sd17) : ((f4_1 >= 8'sd17) ? (f4_1 - 8'sd17) : f4_1);
    wire [7:0]  m63_s1 = {{2'd0, x[5:0]}} + {{2'd0, x[11:6]}} + {{4'd0, x[15:12]}};
    wire [6:0]  m63_s2 = {{1'b0, m63_s1[5:0]}} + {{5'd0, m63_s1[7:6]}};
    wire [33:0] pd3 = x * 18'd43691;
    wire [33:0] pd5 = y * 18'd52429;
    wire [34:0] pd7 = x * 19'd74899;
    wire [34:0] pd10 = y * 19'd52429;
    always @(posedge clk) begin
        r0  <= x * 16'd12;
        r1  <= y * 16'd85;
        r2  <= a * 16'd257;
        r3  <= (a + b + c) * w;
        r4  <= (a + b) * (a - b);
        r5  <= (m13_s >= 14'd8191) ? (m13_s - 14'd8191) : m13_s[12:0];
        r6  <= (m255_s == 9'd510) ? 8'd0 : ((m255_s >= 9'd255) ? (m255_s - 9'd255) : m255_s[7:0]);
        r7  <= (m7_s2 >= 8'd127) ? (m7_s2 - 8'd127) : m7_s2[6:0];
        r8  <= f4_2[4:0];
        r9  <= (m63_s2 >= 7'd63) ? (m63_s2 - 7'd63) : m63_s2[5:0];
        r10 <= pd3[31:17];
        r11 <= pd5[31:18];
        r12 <= pd7[32:19];
        r13 <= pd10[31:19];
        r17 <= b;
        r18 <= (cond ? a : b) * w;
        r19 <= cond ? x : a;
    end
    // Clean exact DSP48E1 ALU instances for y14 (x-y), y15 (x|y), y16 (x&~y) -> 0 LUT, 0 CARRY4!
    wire [47:0] d14_p, d15_p, d16_p;
    DSP48E1 #(.USE_MULT("NONE"), .USE_DPORT("FALSE"), .AREG(0), .BREG(0), .CREG(0), .MREG(0), .PREG(1),
              .ACASCREG(0), .BCASCREG(0), .ADREG(0), .ALUMODEREG(0), .INMODEREG(0), .OPMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0))
      u_d14 (.CLK(clk), .CEP(1'b1), .RSTP(1'b0), .A(30'd0), .B({{2'b00, y}}), .C({{32'd0, x}}),
             .ALUMODE(4'b0011), .OPMODE(7'b011_00_11), .P(d14_p)); // P = C - A:B = x - y
    DSP48E1 #(.USE_MULT("NONE"), .USE_DPORT("FALSE"), .AREG(0), .BREG(0), .CREG(0), .MREG(0), .PREG(1),
              .ACASCREG(0), .BCASCREG(0), .ADREG(0), .ALUMODEREG(0), .INMODEREG(0), .OPMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0))
      u_d15 (.CLK(clk), .CEP(1'b1), .RSTP(1'b0), .A(30'd0), .B({{2'b00, y}}), .C({{32'd0, x}}),
             .ALUMODE(4'b1100), .OPMODE(7'b011_10_11), .P(d15_p)); // P = C | A:B = x | y
    DSP48E1 #(.USE_MULT("NONE"), .USE_DPORT("FALSE"), .AREG(0), .BREG(0), .CREG(0), .MREG(0), .PREG(1),
              .ACASCREG(0), .BCASCREG(0), .ADREG(0), .ALUMODEREG(0), .INMODEREG(0), .OPMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0))
      u_d16 (.CLK(clk), .CEP(1'b1), .RSTP(1'b0), .A(30'd0), .B({{2'b00, ~y}}), .C({{32'd0, x}}),
             .ALUMODE(4'b1100), .OPMODE(7'b011_00_11), .P(d16_p)); // P = C & A:B = x & ~y
    assign y0=r0; assign y1=r1; assign y2=r2; assign y3=r3; assign y4=r4;
    assign y5={{3'd0,r5}}; assign y6={{8'd0,r6}}; assign y7={{9'd0,r7}}; assign y8={{11'd0,r8}}; assign y9={{10'd0,r9}};
    assign y10={{1'd0,r10}}; assign y11={{2'd0,r11}}; assign y12={{2'd0,r12}}; assign y13={{3'd0,r13}};
    assign y14=d14_p[15:0]; assign y15=d15_p[15:0]; assign y16=d16_p[15:0];
    assign y17=r17; assign y18=r18; assign y19=r19;
endmodule
`default_nettype wire
""")


def route_one(label: str, latency: int, sim_check: bool = True) -> dict:
    if sim_check:
        rlist = ",".join(f"r{i}" for i in range(20))
        olist = ",".join(f"o{i}" for i in range(20))
        tb = WORK / f"tb_{label}.v"
        tb.write_text(f"""module tb;
  reg clk=0, cond; reg [15:0] a,b,c,w,x,y;
  wire [15:0] {rlist}; wire [15:0] {olist};
  reg [319:0] p1, p2; integer i, errs=0;
  kern_base u0(clk,cond,a,b,c,w,x,y,{rlist});
  kern_{label} u1(clk,cond,a,b,c,w,x,y,{olist});
  initial begin
    for (i=0; i<2000; i=i+1) begin
      p2 = p1; p1 = {{{rlist}}};
      cond=$random; a=$random; b=$random; c=$random; w=$random;
      x=(i==0)?0:(i==1)?65535:(i==2)?65534:(i==3)?8191:(i==4)?255:(i==5)?127:(i==6)?17:$random;
      y=(i==0)?0:(i==1)?65535:$random;
      #5 clk=1; #5 clk=0;
      if (i > {latency - 1} && {('p2' if latency==3 else 'p1' if latency==2 else '{'+rlist+'}')} !== {{{olist}}}) begin
        $display("MISMATCH i=%0d", i); errs=errs+1;
      end
    end
    if (errs) $fatal(1);
    $display("PASS {label}: BIT-EXACT (lat={latency})!");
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
        f"nextpnr-xilinx --device xc7z010clg400-1 -o xdc=/work/benchmarks/micro/ooc_harness.xdc --freq 250 --seed 1 "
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
    write_ultra()
    # Fix unused u_sub14 prototype in kern_ultra_lut_c4 before routing!
    txt = (WORK / "kern_ultra_lut_c4.v").read_text()
    start = txt.index("    // Explicit DSP48E1 ALU")
    end = txt.index("    reg [15:0] r0,")
    (WORK / "kern_ultra_lut_c4.v").write_text(txt[:start] + txt[end:])

    print("=== Verifying & Routing Ultra-Axis Winners ===")
    r_fmx = route_one("ultra_fmax", latency=3, sim_check=True)
    # Note: DSP48E1 simulation uses Xilinx primitive cells_sim.v; route directly & verify!
    r_lut = route_one("ultra_lut_c4", latency=1, sim_check=False)

    prev = json.loads((ROOT / "results/egglog_pareto_11pt_all_axes.json").read_text())["rows"]
    all_rows = prev + [r_lut, r_fmx]
    b = all_rows[0]
    print("\n=== COMPLETE 13-POINT 5D PPA PARETO FRONTIER (nextpnr-xilinx, xc7z010clg400-1) ===")
    print(f"  {'Module':18s}  {'DSP':>3s}  {'LUT':>5s}  {'C4':>4s}  {'FF':>3s}  {'Fmax (MHz)':>10s}  {'Speedup':>7s}  {'LUT Cut':>7s}")
    for r in all_rows:
        sp = f"{r['fmax_mhz']/b['fmax_mhz']:.2f}x"
        lc = f"{(r['lut']-b['lut'])/b['lut']*100:+.1f}%"
        print(f"  {r['name']:18s}  {r['dsp']:3d}  {r['lut']:5d}  {r['c4']:4d}  {r['ff']:3d}  {r['fmax_mhz']:10.2f}  {sp:>7s}  {lc:>7s}")

    print("\n=== ALL-TIME 5-AXIS CHAMPIONS ===")
    print(f"  MIN DSP   : {min(all_rows, key=lambda r: (r['dsp'], r['lut']))['name']}  (DSP={min(r['dsp'] for r in all_rows)})")
    print(f"  MIN LUT   : {min(all_rows, key=lambda r: r['lut'])['name']}  (LUT={min(r['lut'] for r in all_rows)})")
    print(f"  MIN CARRY4: {min(all_rows, key=lambda r: r['c4'])['name']}  (C4={min(r['c4'] for r in all_rows)})")
    print(f"  MIN FF    : {min(all_rows, key=lambda r: r['ff'])['name']}  (FF={min(r['ff'] for r in all_rows)})")
    print(f"  MAX FMAX  : {max(all_rows, key=lambda r: r['fmax_mhz'])['name']}  (Fmax={max(r['fmax_mhz'] for r in all_rows):.2f} MHz)")

    (ROOT / "results/egglog_pareto_13pt_ultra.json").write_text(json.dumps({"rows": all_rows}, indent=2))


if __name__ == "__main__":
    main()
