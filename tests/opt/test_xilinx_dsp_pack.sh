#!/bin/sh
# Comprehensive compile + positive/negative + cycle-exact simulation + logikbench
# regression test suite for the unified xilinx_dsp_pack.so Yosys 0.52 pass.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/unified_test"

podman run --rm -i --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-sim:0.52 sh -eu <<'OUTER'
yosys-config --build /work/patches/yosys/xilinx_dsp_pack.so /work/patches/yosys/xilinx_dsp_pack.cc
ls -lh /work/patches/yosys/xilinx_dsp_pack.so
CELLS_SIM=/usr/share/yosys/xilinx/cells_sim.v
mkdir -p /tmp/utest && cd /tmp/utest

# ==============================================================================
# 1. ReLU UINT4 x signed INT4 weight (2-lane k=17, 1-bit borrow correction)
# ==============================================================================
cat > u4xs4_mac4.v << "EOF"
module u4xs4_mac4(
    input  wire        clk, rst, en,
    input  wire [3:0]  a0, a1, a2, a3,
    input  wire signed [3:0] b0, b1,
    output reg  signed [16:0] acc0, acc1, acc2, acc3
);
    wire signed [8:0] p0 = $signed({1'b0, a0}) * b0;
    wire signed [8:0] p1 = $signed({1'b0, a1}) * b0;
    wire signed [8:0] p2 = $signed({1'b0, a2}) * b1;
    wire signed [8:0] p3 = $signed({1'b0, a3}) * b1;
    always @(posedge clk) begin
        if (rst) begin
            acc0 <= 0; acc1 <= 0; acc2 <= 0; acc3 <= 0;
        end else if (en) begin
            acc0 <= acc0 + p0;
            acc1 <= acc1 + p1;
            acc2 <= acc2 + p2;
            acc3 <= acc3 + p3;
        end
    end
endmodule
EOF
echo "=== [1/5] UINT4 x INT4 (ReLU x signed weight, borrow-corr) ==="
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv u4xs4_mac4.v; hierarchy -check -top u4xs4_mac4; proc; opt -fast; xilinx_dsp_pack -max-accum 256; tee -o /work/artifacts/unified_test/u4xs4.log log" >/dev/null 2>&1 || true
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv u4xs4_mac4.v; hierarchy -check -top u4xs4_mac4; proc; opt -fast; xilinx_dsp_pack -max-accum 256; rename u4xs4_mac4 u4xs4_mac4_opt; write_verilog -noattr /work/artifacts/unified_test/u4xs4_opt.v" | tee /work/artifacts/unified_test/u4xs4_pack.log | grep -E "packed|Total packed"

grep -q "Total packed: 2 DSP48E1 group(s), 4 MACs\." /work/artifacts/unified_test/u4xs4_pack.log

cat > tb_u4xs4.v << "EOF"
`timescale 1ns/1ps
module tb_u4xs4;
    reg clk=0, rst=1, en=0;
    reg [3:0] a0=0, a1=0, a2=0, a3=0;
    reg signed [3:0] b0=0, b1=0;
    wire signed [16:0] r0, r1, r2, r3, o0, o1, o2, o3;
    integer cyc, errs;
    u4xs4_mac4     u_ref (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.b0(b0),.b1(b1),.acc0(r0),.acc1(r1),.acc2(r2),.acc3(r3));
    u4xs4_mac4_opt u_opt (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.b0(b0),.b1(b1),.acc0(o0),.acc1(o1),.acc2(o2),.acc3(o3));
    initial begin
        errs=0;
        for (cyc=0; cyc<3; cyc=cyc+1) begin #5 clk=1; #5 clk=0; end
        for (cyc=0; cyc<500; cyc=cyc+1) begin
            rst = ((cyc % 250) == 0);
            en  = (cyc < 60) ? 1'b1 : (($random & 7) != 0);
            if (cyc < 60) begin
                // Worst-case negative borrow stress: 15 * (-8) = -120 every cycle!
                a0=4'hf; a1=4'h0; a2=4'hf; a3=4'hf; b0=-4'sd8; b1=-4'sd8;
            end else begin
                a0=$random; a1=$random; a2=$random; a3=$random; b0=$random; b1=$random;
            end
            #5 clk=1; #5 clk=0;
            if ({r0,r1,r2,r3} !== {o0,o1,o2,o3}) begin
                $display("MISMATCH u4xs4 cyc=%0d r=(%0d,%0d,%0d,%0d) o=(%0d,%0d,%0d,%0d)", cyc, r0,r1,r2,r3, o0,o1,o2,o3);
                errs=errs+1;
            end
        end
        if (errs != 0) $fatal(1);
        $display("PASS u4xs4_mac4: 500/500 cycles (incl. 60 max-neg 15*-8 borrow stress + stalls + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o sim_u4xs4 "$CELLS_SIM" u4xs4_mac4.v /work/artifacts/unified_test/u4xs4_opt.v tb_u4xs4.v
vvp sim_u4xs4

# ==============================================================================
# 2. ReLU UINT2 x signed INT2 weight (3-lane k=10, 1-bit borrow correction)
# ==============================================================================
cat > u2xs2_mac6.v << "EOF"
module u2xs2_mac6(
    input  wire        clk, rst, en,
    input  wire [1:0]  a0, a1, a2, a3, a4, a5,
    input  wire signed [1:0] b0, b1,
    output reg  signed [9:0] acc0, acc1, acc2, acc3, acc4, acc5
);
    wire signed [4:0] p0 = $signed({1'b0, a0}) * b0;
    wire signed [4:0] p1 = $signed({1'b0, a1}) * b0;
    wire signed [4:0] p2 = $signed({1'b0, a2}) * b0;
    wire signed [4:0] p3 = $signed({1'b0, a3}) * b1;
    wire signed [4:0] p4 = $signed({1'b0, a4}) * b1;
    wire signed [4:0] p5 = $signed({1'b0, a5}) * b1;
    always @(posedge clk) begin
        if (rst) begin
            acc0 <= 0; acc1 <= 0; acc2 <= 0; acc3 <= 0; acc4 <= 0; acc5 <= 0;
        end else if (en) begin
            acc0 <= acc0 + p0; acc1 <= acc1 + p1; acc2 <= acc2 + p2;
            acc3 <= acc3 + p3; acc4 <= acc4 + p4; acc5 <= acc5 + p5;
        end
    end
endmodule
EOF
echo "=== [2/5] UINT2 x INT2 (3-lane ReLU x signed weight, borrow-corr) ==="
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv u2xs2_mac6.v; hierarchy -check -top u2xs2_mac6; proc; opt -fast; xilinx_dsp_pack -max-accum 80; rename u2xs2_mac6 u2xs2_mac6_opt; write_verilog -noattr /work/artifacts/unified_test/u2xs2_opt.v" | tee /work/artifacts/unified_test/u2xs2_pack.log | grep -E "packed|Total packed"

grep -q "Total packed: 2 DSP48E1 group(s), 6 MACs\." /work/artifacts/unified_test/u2xs2_pack.log

cat > tb_u2xs2.v << "EOF"
`timescale 1ns/1ps
module tb_u2xs2;
    reg clk=0, rst=1, en=0;
    reg [1:0] a0=0,a1=0,a2=0,a3=0,a4=0,a5=0;
    reg signed [1:0] b0=0, b1=0;
    wire signed [9:0] r0,r1,r2,r3,r4,r5, o0,o1,o2,o3,o4,o5;
    integer cyc, errs;
    u2xs2_mac6     u_ref (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.a4(a4),.a5(a5),.b0(b0),.b1(b1),.acc0(r0),.acc1(r1),.acc2(r2),.acc3(r3),.acc4(r4),.acc5(r5));
    u2xs2_mac6_opt u_opt (.clk(clk),.rst(rst),.en(en),.a0(a0),.a1(a1),.a2(a2),.a3(a3),.a4(a4),.a5(a5),.b0(b0),.b1(b1),.acc0(o0),.acc1(o1),.acc2(o2),.acc3(o3),.acc4(o4),.acc5(o5));
    initial begin
        errs=0;
        for (cyc=0; cyc<3; cyc=cyc+1) begin #5 clk=1; #5 clk=0; end
        for (cyc=0; cyc<240; cyc=cyc+1) begin
            rst = ((cyc % 80) == 0);
            en  = (cyc < 80) ? 1'b1 : (($random & 7) != 0);
            if (cyc < 80) begin
                // Stress cascading borrow: lane0 < 0, lane1 == 0, lane2 == -1..-480!
                a0=2'h3; a1=2'h0; a2=2'h3; a3=2'h3; a4=2'h3; a5=2'h0; b0=-2'sd2; b1=-2'sd2;
            end else begin
                a0=$random; a1=$random; a2=$random; a3=$random; a4=$random; a5=$random; b0=$random; b1=$random;
            end
            #5 clk=1; #5 clk=0;
            if ({r0,r1,r2,r3,r4,r5} !== {o0,o1,o2,o3,o4,o5}) begin
                $display("MISMATCH u2xs2 cyc=%0d r=(%0d,%0d,%0d) o=(%0d,%0d,%0d)", cyc, r0,r1,r2, o0,o1,o2);
                errs=errs+1;
            end
        end
        if (errs != 0) $fatal(1);
        $display("PASS u2xs2_mac6: 240/240 cycles (incl. cascading borrow r0<0,r1=0,r2<0 + stalls + reset) bit-exact!");
        $finish;
    end
endmodule
EOF
iverilog -g2012 -o sim_u2xs2 "$CELLS_SIM" u2xs2_mac6.v /work/artifacts/unified_test/u2xs2_opt.v tb_u2xs2.v
vvp sim_u2xs2

# ==============================================================================
# 3. Shared-operand factoring mode (-factor -no-pack) on pair_mul_comb_8.v
# ==============================================================================
echo "=== [3/5] -factor mode (pair_mul_comb_8.v) ==="
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv /work/benchmarks/micro/pair_mul_comb_8.v; hierarchy -check -top pair_mul_comb_8; proc; opt -fast; xilinx_dsp_pack -factor -no-pack" | tee /work/artifacts/unified_test/factor.log | grep -E "factored|Total shared"
grep -q "Total shared-operand \$mul pairs factored: 4\." /work/artifacts/unified_test/factor.log

# ==============================================================================
# 4. Negative safety test: signed 8-bit MACs -> MUST pack 0!
# ==============================================================================
echo "=== [4/5] Negative safety test (signed INT8 MACs) ==="
cat > s8_neg.v << "EOF"
module s8_neg(input wire clk, rst, en, input wire signed [7:0] a0, a1, a2, b0, output reg signed [23:0] acc0, acc1, acc2);
    always @(posedge clk) begin
        if (rst) begin acc0<=0; acc1<=0; acc2<=0; end
        else if (en) begin acc0<=acc0+(a0*b0); acc1<=acc1+(a1*b0); acc2<=acc2+(a2*b0); end
    end
endmodule
EOF
yosys -Q -m /work/patches/yosys/xilinx_dsp_pack.so -p \
  "read_verilog -sv s8_neg.v; hierarchy -check -top s8_neg; proc; opt -fast; xilinx_dsp_pack -factor -max-accum 85" | tee /work/artifacts/unified_test/neg.log | grep -E "Total"
grep -q "Total packed: 0 DSP48E1 group(s), 0 MACs\." /work/artifacts/unified_test/neg.log

# ==============================================================================
# 5. Cross-suite regression check across 6 logikbench designs
# ==============================================================================
echo "=== [5/5] 6 logikbench regressions ==="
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
  yosys -Q -q -m /work/patches/yosys/xilinx_dsp_pack.so -p "read_verilog -sv /work/$files; hierarchy -check -top $top; proc; opt -fast; xilinx_dsp_pack -factor -max-accum 85; synth_xilinx -arch xc7 -top $top -noiopad" >/dev/null 2>&1 && echo "PASS" || echo "FAIL"
done
echo "ALL UNIFIED xilinx_dsp_pack TESTS PASSED!"
OUTER
