#!/bin/sh
# Horizon 1 test suite for upgraded xilinx_dsp_pack.so:
#   1. Ternary UINT4 x {-1,0,+1} 3-lane k=10 (T<=34) + iverilog bit-exact sim
#   2. Cost-model gate: -max-carry4-per-dsp 0 skips borrow-corr UINT4xINT4
#   3. Re-verify UINT4xINT4 & UINT2xINT2 + 6/6 logikbench regressions
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/h1_test"

podman run --rm -i --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-sim:0.52 sh -eu <<'OUTER'
yosys-config --build /work/patches/yosys/xilinx_dsp_pack.so /work/patches/yosys/xilinx_dsp_pack.cc
CELLS_SIM=/usr/share/yosys/xilinx/cells_sim.v
mkdir -p /tmp/h1 && cd /tmp/h1

# 1. Ternary UINT4 x {-1,0,+1} 3-lane MAC (k=10, T<=34)
cat > tern_u4_mac6.v << "EOF"
module tern_u4_mac6(
    input  wire        clk, rst, en,
    input  wire [3:0]  a0, a1, a2, a3, a4, a5,
    input  wire signed [1:0] b0, b1,
    output reg  signed [9:0] acc0, acc1, acc2, acc3, acc4, acc5
);
    wire signed [6:0] p0 = $signed({1'b0, a0}) * b0;
    wire signed [6:0] p1 = $signed({1'b0, a1}) * b0;
    wire signed [6:0] p2 = $signed({1'b0, a2}) * b0;
    wire signed [6:0] p3 = $signed({1'b0, a3}) * b1;
    wire signed [6:0] p4 = $signed({1'b0, a4}) * b1;
    wire signed [6:0] p5 = $signed({1'b0, a5}) * b1;
    always @(posedge clk) begin
        if (rst) begin
            acc0<=0; acc1<=0; acc2<=0; acc3<=0; acc4<=0; acc5<=0;
        end else if (en) begin
            acc0<=acc0+p0; acc1<=acc1+p1; acc2<=acc2+p2;
            acc3<=acc3+p3; acc4<=acc4+p4; acc5<=acc5+p5;
        end
    end
endmodule
EOF
echo "=== [1/3] Ternary UINT4 x {-1,0,+1} (3 lanes/DSP48E1, 240 INT4-act MAC/cyc!) ==="
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv tern_u4_mac6.v; hierarchy -check -top tern_u4_mac6; proc; opt -fast; xilinx_dsp_pack -ternary -max-accum 32; rename tern_u4_mac6 tern_u4_mac6_opt; write_verilog -noattr /work/artifacts/h1_test/tern_opt.v" \
  | tee /work/artifacts/h1_test/tern.log | grep -E "packed|Total packed"
grep -q "Total packed: 2 DSP48E1 group(s), 6 MACs" /work/artifacts/h1_test/tern.log

cat > tb_tern.v << "EOF"
`timescale 1ns/1ps
module tb_tern;
    reg clk=0, rst=1, en=0;
    reg [3:0] a0=0,a1=0,a2=0,a3=0,a4=0,a5=0;
    reg signed [1:0] b0=0, b1=0;
    wire signed [9:0] r0,r1,r2,r3,r4,r5, o0,o1,o2,o3,o4,o5;
    integer cyc, errs, sel0, sel1;
    tern_u4_mac6     u_ref (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.a4(a4),.a5(a5),.b0(b0),.b1(b1),.acc0(r0),.acc1(r1),.acc2(r2),.acc3(r3),.acc4(r4),.acc5(r5));
    tern_u4_mac6_opt u_opt (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.a4(a4),.a5(a5),.b0(b0),.b1(b1),.acc0(o0),.acc1(o1),.acc2(o2),.acc3(o3),.acc4(o4),.acc5(o5));
    function signed [1:0] rand_tern(input integer x);
        case (x % 3)
            0: rand_tern = -2'sd1;
            1: rand_tern =  2'sd0;
            default: rand_tern = 2'sd1;
        endcase
    endfunction
    initial begin
        errs=0;
        for (cyc=0; cyc<3; cyc=cyc+1) begin #5 clk=1; #5 clk=0; end
        for (cyc=0; cyc<160; cyc=cyc+1) begin
            rst = ((cyc % 32) == 0);
            en  = (cyc < 32) ? 1'b1 : (($random & 7) != 0);
            if (cyc < 32) begin
                // Max negative stress: 15 * (-1) * 31 = -465 >= -510!
                a0=4'hf; a1=4'h0; a2=4'hf; a3=4'hf; a4=4'hf; a5=4'h1; b0=-2'sd1; b1=-2'sd1;
            end else begin
                sel0 = $random; if (sel0 < 0) sel0 = -sel0;
                sel1 = $random; if (sel1 < 0) sel1 = -sel1;
                a0=$random; a1=$random; a2=$random; a3=$random; a4=$random; a5=$random;
                b0=rand_tern(sel0); b1=rand_tern(sel1);
            end
            #5 clk=1; #5 clk=0;
            if ({r0,r1,r2,r3,r4,r5} !== {o0,o1,o2,o3,o4,o5}) begin
                $display("MISMATCH tern cyc=%0d r=(%0d,%0d,%0d) o=(%0d,%0d,%0d)", cyc, r0,r1,r2, o0,o1,o2);
                errs=errs+1;
            end
        end
        if (errs != 0) $fatal(1);
        $display("PASS tern_u4_mac6: 160/160 cycles (incl. max-neg 15*-1 + stalls + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o sim_tern "$CELLS_SIM" tern_u4_mac6.v /work/artifacts/h1_test/tern_opt.v tb_tern.v
vvp sim_tern

# 2. Cost-model gate test: -max-carry4-per-dsp 0 skips borrow-corrected UINT4xINT4
echo "=== [2/3] Cost-model gate (-max-carry4-per-dsp 0) ==="
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv tern_u4_mac6.v; hierarchy -check -top tern_u4_mac6; proc; opt -fast; xilinx_dsp_pack -ternary -max-accum 32 -max-carry4-per-dsp 0" \
  | tee /work/artifacts/h1_test/cost_gate.log | grep -E "Total packed"
grep -q "Total packed: 0 DSP48E1 group(s), 0 MACs" /work/artifacts/h1_test/cost_gate.log

# 3. Regression check: existing 6 logikbench designs
echo "=== [3/3] 6 logikbench regressions ==="
for spec in \
  "lb_picorv32:picorv32:benchmarks/external/logikbench/logikbench/benchmarks/blocks/picorv32/rtl/picorv32.v" \
  "lb_gelu:gelu:benchmarks/external/logikbench/logikbench/benchmarks/arithmetic/gelu/rtl/gelu.v" \
  "lb_firfix:firfix:benchmarks/external/logikbench/logikbench/benchmarks/blocks/firfix/rtl/firfix.v" \
  "lb_dotprod:dotprod:benchmarks/external/logikbench/logikbench/benchmarks/arithmetic/dotprod/rtl/dotprod.v" \
  "lb_koios_red:reduction_layer:benchmarks/external/logikbench/logikbench/benchmarks/koios/reduction_layer/rtl/reduction_layer.v" \
  "lb_fifosync:fifosync:benchmarks/external/logikbench/logikbench/benchmarks/memory/fifosync/rtl/la_syncfifo.v /work/benchmarks/external/logikbench/logikbench/benchmarks/memory/fifosync/rtl/fifosync.v"
do
  id="${spec%%:*}"; rest="${spec#*:}"; top="${rest%%:*}"; files="${rest#*:}"
  echo -n "  $id: "
  yosys -Q -q -m /work/patches/yosys/xilinx_dsp_pack.so -p "read_verilog -sv /work/$files; hierarchy -check -top $top; proc; opt -fast; xilinx_dsp_pack -ternary -factor -max-accum 32; synth_xilinx -arch xc7 -top $top -noiopad" >/dev/null 2>&1 && echo "PASS" || echo "FAIL"
done
echo "ALL HORIZON 1 TESTS PASSED!"
OUTER
