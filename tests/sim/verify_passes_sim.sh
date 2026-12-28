#!/bin/sh
# Post-pass cycle-by-cycle simulation equivalence verification using Icarus Verilog.
# Compares unmodified behavioral RTL against Yosys write_verilog netlists AFTER:
#   1. factor_shared_mul.so  (pair_mul_comb_8)
#   2. pack_narrow_mac.so    (u4_mac8, 250 random cycles with reset every 200 cycles <= 582)
#   3. pack_u2_mac.so        (u2_mac12, 300 random cycles with reset every 100 cycles <= 113)
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/sim_verify"

podman run --rm -i --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-sim:0.52 sh -eu <<'OUTER'
CELLS_SIM=/usr/share/yosys/xilinx/cells_sim.v
if [ ! -f "$CELLS_SIM" ]; then
    CELLS_SIM=$(find /usr /opt -name "cells_sim.v" 2>/dev/null | grep xilinx | head -n 1)
fi
echo "Using Xilinx sim primitives: $CELLS_SIM"
mkdir -p /tmp/sim && cd /tmp/sim

# ==============================================================================
# 1. factor_shared_mul.so on pair_mul_comb_8 (256 random input vectors)
# ==============================================================================
echo "=== [1/3] Simulating factor_shared_mul.so (pair_mul_comb_8) ==="
yosys -Q -q -m /work/patches/yosys/factor_shared_mul.so -p \
  "read_verilog -sv /work/benchmarks/micro/pair_mul_comb_8.v; hierarchy -check -top pair_mul_comb_8; proc; opt -fast; factor_shared_mul; opt -fast; rename pair_mul_comb_8 pair_mul_comb_8_opt; write_verilog -noattr /work/artifacts/sim_verify/pair_mul_comb_8_opt.v"

cat > /tmp/sim/tb_factor.v << "EOF"
`timescale 1ns/1ps
module tb_factor;
    reg clk = 0, rst = 1, en = 0;
    reg [63:0] a_vec = 0;
    reg [31:0] b_vec = 0;
    wire signed [31:0] acc_ref, acc_opt;
    integer i, errs;

    pair_mul_comb_8     u_ref (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec), .acc(acc_ref));
    pair_mul_comb_8_opt u_opt (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec), .acc(acc_opt));

    initial begin
        errs = 0;
        for (i = 0; i < 3; i = i + 1) begin
            #5 clk = 1; #5 clk = 0;
        end
        for (i = 0; i < 512; i = i + 1) begin
            rst = (i == 256);
            en  = (i < 16) ? 1'b1 : (($random & 7) != 0);
            if (i < 8) begin
                // Signed corner cases: -128, +127
                a_vec = {8'h80, 8'h80, 8'h7f, 8'h7f, 8'h80, 8'h7f, 8'h00, 8'hff};
                b_vec = {8'h80, 8'h7f, 8'h80, 8'hff};
            end else begin
                a_vec = {$random, $random};
                b_vec = $random;
            end
            #5 clk = 1; #5 clk = 0;
            if (acc_ref !== acc_opt) begin
                $display("MISMATCH cycle=%0d ref=%0d opt=%0d", i, acc_ref, acc_opt);
                errs = errs + 1;
            end
        end
        if (errs != 0) begin
            $display("FAIL factor_shared_mul: %0d mismatches", errs);
            $fatal(1);
        end
        $display("PASS factor_shared_mul: 512/512 cycles (incl. signed min/max + stall + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o /tmp/sim/sim_factor \
  /work/benchmarks/micro/pair_mul_comb_8.v \
  /work/artifacts/sim_verify/pair_mul_comb_8_opt.v \
  /tmp/sim/tb_factor.v
vvp /tmp/sim/sim_factor

# ==============================================================================
# 2. pack_narrow_mac.so on u4_mac8 (300 random cycles, reset at 0 & 200 <= 582)
# ==============================================================================
echo "=== [2/3] Simulating pack_narrow_mac.so (u4_mac8 -> 4x DSP48E1) ==="
cat > /tmp/sim/u4_mac8.v << "EOF"
module u4_mac8(
    input  wire        clk, rst, en,
    input  wire [3:0]  a0, a1, a2, a3, a4, a5, a6, a7,
    input  wire [3:0]  b0, b1, b2, b3,
    output reg  [16:0] acc0, acc1, acc2, acc3, acc4, acc5, acc6, acc7
);
    always @(posedge clk) begin
        if (rst) begin
            acc0 <= 0; acc1 <= 0; acc2 <= 0; acc3 <= 0;
            acc4 <= 0; acc5 <= 0; acc6 <= 0; acc7 <= 0;
        end else if (en) begin
            acc0 <= acc0 + (a0 * b0);
            acc1 <= acc1 + (a1 * b0);
            acc2 <= acc2 + (a2 * b1);
            acc3 <= acc3 + (a3 * b1);
            acc4 <= acc4 + (a4 * b2);
            acc5 <= acc5 + (a5 * b2);
            acc6 <= acc6 + (a6 * b3);
            acc7 <= acc7 + (a7 * b3);
        end
    end
endmodule
EOF
yosys -Q -q -m /work/patches/yosys/pack_narrow_mac.so -p \
  "read_verilog -sv /tmp/sim/u4_mac8.v; hierarchy -check -top u4_mac8; proc; opt -fast; pack_narrow_mac -max-accum 512; rename u4_mac8 u4_mac8_opt; write_verilog -noattr /work/artifacts/sim_verify/u4_mac8_opt.v"

cat > /tmp/sim/tb_u4.v << "EOF"
`timescale 1ns/1ps
module tb_u4;
    reg clk = 0, rst = 1, en = 0;
    reg [3:0] a0, a1, a2, a3, a4, a5, a6, a7, b0, b1, b2, b3;
    wire [16:0] r0, r1, r2, r3, r4, r5, r6, r7;
    wire [16:0] o0, o1, o2, o3, o4, o5, o6, o7;
    integer cyc, errs;

    u4_mac8 u_ref (
        .clk(clk), .rst(rst), .en(en),
        .a0(a0), .a1(a1), .a2(a2), .a3(a3), .a4(a4), .a5(a5), .a6(a6), .a7(a7),
        .b0(b0), .b1(b1), .b2(b2), .b3(b3),
        .acc0(r0), .acc1(r1), .acc2(r2), .acc3(r3), .acc4(r4), .acc5(r5), .acc6(r6), .acc7(r7)
    );
    u4_mac8_opt u_opt (
        .clk(clk), .rst(rst), .en(en),
        .a0(a0), .a1(a1), .a2(a2), .a3(a3), .a4(a4), .a5(a5), .a6(a6), .a7(a7),
        .b0(b0), .b1(b1), .b2(b2), .b3(b3),
        .acc0(o0), .acc1(o1), .acc2(o2), .acc3(o3), .acc4(o4), .acc5(o5), .acc6(o6), .acc7(o7)
    );

    initial begin
        errs = 0;
        a0=0; a1=0; a2=0; a3=0; a4=0; a5=0; a6=0; a7=0; b0=0; b1=0; b2=0; b3=0;
        // Cycle 0..2: reset
        for (cyc = 0; cyc < 3; cyc = cyc + 1) begin
            #5 clk = 1; #5 clk = 0;
        end
        // 500 random cycles with worst-case bursts and mid-run reset at 250
        for (cyc = 0; cyc < 500; cyc = cyc + 1) begin
            rst = (cyc == 250);
            en  = (cyc < 40) ? 1'b1 : (($random & 7) != 0);
            if (cyc < 40) begin
                // Stress corner case: max values 15 * 15
                a0=4'hf; a1=4'hf; a2=4'h0; a3=4'hf; a4=4'h1; a5=4'he; a6=4'h8; a7=4'h7;
                b0=4'hf; b1=4'hf; b2=4'hf; b3=4'hf;
            end else begin
                a0=$random; a1=$random; a2=$random; a3=$random;
                a4=$random; a5=$random; a6=$random; a7=$random;
                b0=$random; b1=$random; b2=$random; b3=$random;
            end
            #5 clk = 1; #5 clk = 0;
            if ({r0,r1,r2,r3,r4,r5,r6,r7} !== {o0,o1,o2,o3,o4,o5,o6,o7}) begin
                $display("MISMATCH cyc=%0d r0=%0d o0=%0d r1=%0d o1=%0d", cyc, r0, o0, r1, o1);
                errs = errs + 1;
            end
        end
        if (errs != 0) begin
            $display("FAIL pack_narrow_mac: %0d mismatches", errs);
            $fatal(1);
        end
        $display("PASS pack_narrow_mac: 500/500 cycles (incl. 40 max-value 15*15 + stall + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o /tmp/sim/sim_u4 \
  "$CELLS_SIM" \
  /tmp/sim/u4_mac8.v \
  /work/artifacts/sim_verify/u4_mac8_opt.v \
  /tmp/sim/tb_u4.v
vvp /tmp/sim/sim_u4

# ==============================================================================
# 3. pack_u2_mac.so on u2_mac12 (300 random cycles, reset every 100 <= 113)
# ==============================================================================
echo "=== [3/3] Simulating pack_u2_mac.so (u2_mac12 -> 4x DSP48E1) ==="
cat > /tmp/sim/u2_mac12.v << "EOF"
module u2_mac12(
    input  wire       clk, rst, en,
    input  wire [1:0] a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11,
    input  wire [1:0] b0, b1, b2, b3,
    output reg  [9:0] acc0, acc1, acc2, acc3, acc4, acc5, acc6, acc7, acc8, acc9, acc10, acc11
);
    always @(posedge clk) begin
        if (rst) begin
            acc0 <= 0; acc1 <= 0; acc2 <= 0;
            acc3 <= 0; acc4 <= 0; acc5 <= 0;
            acc6 <= 0; acc7 <= 0; acc8 <= 0;
            acc9 <= 0; acc10 <= 0; acc11 <= 0;
        end else if (en) begin
            acc0  <= acc0  + (a0  * b0);
            acc1  <= acc1  + (a1  * b0);
            acc2  <= acc2  + (a2  * b0);
            acc3  <= acc3  + (a3  * b1);
            acc4  <= acc4  + (a4  * b1);
            acc5  <= acc5  + (a5  * b1);
            acc6  <= acc6  + (a6  * b2);
            acc7  <= acc7  + (a7  * b2);
            acc8  <= acc8  + (a8  * b2);
            acc9  <= acc9  + (a9  * b3);
            acc10 <= acc10 + (a10 * b3);
            acc11 <= acc11 + (a11 * b3);
        end
    end
endmodule
EOF
yosys -Q -q -m /work/patches/yosys/pack_u2_mac.so -p \
  "read_verilog -sv /tmp/sim/u2_mac12.v; hierarchy -check -top u2_mac12; proc; opt -fast; pack_u2_mac -max-accum 113; rename u2_mac12 u2_mac12_opt; write_verilog -noattr /work/artifacts/sim_verify/u2_mac12_opt.v"

cat > /tmp/sim/tb_u2.v << "EOF"
`timescale 1ns/1ps
module tb_u2;
    reg clk = 0, rst = 1, en = 0;
    reg [1:0] a0, a1, a2, a3, a4, a5, a6, a7, a8, a9, a10, a11, b0, b1, b2, b3;
    wire [9:0] r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, r11;
    wire [9:0] o0, o1, o2, o3, o4, o5, o6, o7, o8, o9, o10, o11;
    integer cyc, errs;

    u2_mac12 u_ref (
        .clk(clk), .rst(rst), .en(en),
        .a0(a0), .a1(a1), .a2(a2), .a3(a3), .a4(a4), .a5(a5),
        .a6(a6), .a7(a7), .a8(a8), .a9(a9), .a10(a10), .a11(a11),
        .b0(b0), .b1(b1), .b2(b2), .b3(b3),
        .acc0(r0), .acc1(r1), .acc2(r2), .acc3(r3), .acc4(r4), .acc5(r5),
        .acc6(r6), .acc7(r7), .acc8(r8), .acc9(r9), .acc10(r10), .acc11(r11)
    );
    u2_mac12_opt u_opt (
        .clk(clk), .rst(rst), .en(en),
        .a0(a0), .a1(a1), .a2(a2), .a3(a3), .a4(a4), .a5(a5),
        .a6(a6), .a7(a7), .a8(a8), .a9(a9), .a10(a10), .a11(a11),
        .b0(b0), .b1(b1), .b2(b2), .b3(b3),
        .acc0(o0), .acc1(o1), .acc2(o2), .acc3(o3), .acc4(o4), .acc5(o5),
        .acc6(o6), .acc7(o7), .acc8(o8), .acc9(o9), .acc10(o10), .acc11(o11)
    );

    initial begin
        errs = 0;
        a0=0; a1=0; a2=0; a3=0; a4=0; a5=0; a6=0; a7=0; a8=0; a9=0; a10=0; a11=0;
        b0=0; b1=0; b2=0; b3=0;
        for (cyc = 0; cyc < 3; cyc = cyc + 1) begin
            #5 clk = 1; #5 clk = 0;
        end
        // 300 cycles resetting every 100 cycles (exact limit is 113)
        for (cyc = 0; cyc < 300; cyc = cyc + 1) begin
            rst = ((cyc % 100) == 0);
            en  = (cyc < 100) ? 1'b1 : (($random & 7) != 0);
            if (cyc < 100) begin
                // Max-value stress: 3 * 3 = 9 per cycle for 99 cycles -> 891 <= 1023
                a0=2'h3; a1=2'h3; a2=2'h3; a3=2'h0; a4=2'h3; a5=2'h1;
                a6=2'h2; a7=2'h3; a8=2'h0; a9=2'h3; a10=2'h2; a11=2'h1;
                b0=2'h3; b1=2'h3; b2=2'h3; b3=2'h3;
            end else begin
                a0=$random; a1=$random; a2=$random; a3=$random; a4=$random; a5=$random;
                a6=$random; a7=$random; a8=$random; a9=$random; a10=$random; a11=$random;
                b0=$random; b1=$random; b2=$random; b3=$random;
            end
            #5 clk = 1; #5 clk = 0;
            if ({r0,r1,r2,r3,r4,r5,r6,r7,r8,r9,r10,r11} !== {o0,o1,o2,o3,o4,o5,o6,o7,o8,o9,o10,o11}) begin
                $display("MISMATCH cyc=%0d r0=%0d o0=%0d r1=%0d o1=%0d r2=%0d o2=%0d", cyc, r0, o0, r1, o1, r2, o2);
                errs = errs + 1;
            end
        end
        if (errs != 0) begin
            $display("FAIL pack_u2_mac: %0d mismatches", errs);
            $fatal(1);
        end
        $display("PASS pack_u2_mac: 300/300 cycles (incl. 99 max-value 3*3 + stall + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o /tmp/sim/sim_u2 \
  "$CELLS_SIM" \
  /tmp/sim/u2_mac12.v \
  /work/artifacts/sim_verify/u2_mac12_opt.v \
  /tmp/sim/tb_u2.v
vvp /tmp/sim/sim_u2
echo "ALL POST-PASS SIMULATION VERIFICATIONS PASSED!"
OUTER
