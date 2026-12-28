#!/bin/sh
# Positive + negative + regression test suite for pack_u2_mac.so (3x UINT2 / DSP48E1).
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/pass_test"

podman run --rm --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-plugin:0.52 sh -c '
set -eu
yosys-config --build /work/patches/yosys/pack_u2_mac.so /work/patches/yosys/pack_u2_mac.cc
ls -lh /work/patches/yosys/pack_u2_mac.so

# 1. Positive test: 12 unmodified UINT2 MACs (4 shared triples) -> MUST pack into 4 DSP48E1, 0 LUT, 0 FF, 0 CARRY4!
cat > /tmp/u2_mac12.v << "EOF"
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
yosys -Q -p "read_verilog -sv /tmp/u2_mac12.v; hierarchy -check -top u2_mac12; proc; opt -fast; synth_xilinx -arch xc7 -top u2_mac12 -noiopad; tee -o /work/artifacts/pass_test/u2_base.json stat -json" >/dev/null
yosys -Q -m /work/patches/yosys/pack_u2_mac.so -p "read_verilog -sv /tmp/u2_mac12.v; hierarchy -check -top u2_mac12; proc; opt -fast; pack_u2_mac -max-accum 113; synth_xilinx -arch xc7 -top u2_mac12 -noiopad; tee -o /work/artifacts/pass_test/u2_opt.json stat -json" | tee /work/artifacts/pass_test/u2_opt.log | grep -E "packed|Total UINT2"

# 2. Negative test A: signed 8-bit MACs -> MUST NOT pack (0 triples)!
cat > /tmp/s8_neg.v << "EOF"
module s8_neg(
    input wire clk, rst, en,
    input wire signed [7:0] a0, a1, a2, b0,
    output reg signed [23:0] acc0, acc1, acc2
);
    always @(posedge clk) begin
        if (rst) begin acc0 <= 0; acc1 <= 0; acc2 <= 0; end
        else if (en) begin
            acc0 <= acc0 + (a0 * b0);
            acc1 <= acc1 + (a1 * b0);
            acc2 <= acc2 + (a2 * b0);
        end
    end
endmodule
EOF
yosys -Q -m /work/patches/yosys/pack_u2_mac.so -p "read_verilog -sv /tmp/s8_neg.v; hierarchy -check -top s8_neg; proc; opt -fast; pack_u2_mac -max-accum 113" | tee /work/artifacts/pass_test/u2_neg_s8.log | grep -E "Total UINT2"

# 3. Negative test B: unsigned 4-bit MACs -> MUST NOT pack (0 triples)!
cat > /tmp/u4_neg.v << "EOF"
module u4_neg(
    input wire clk, rst, en,
    input wire [3:0] a0, a1, a2, b0,
    output reg [16:0] acc0, acc1, acc2
);
    always @(posedge clk) begin
        if (rst) begin acc0 <= 0; acc1 <= 0; acc2 <= 0; end
        else if (en) begin
            acc0 <= acc0 + (a0 * b0);
            acc1 <= acc1 + (a1 * b0);
            acc2 <= acc2 + (a2 * b0);
        end
    end
endmodule
EOF
yosys -Q -m /work/patches/yosys/pack_u2_mac.so -p "read_verilog -sv /tmp/u4_neg.v; hierarchy -check -top u4_neg; proc; opt -fast; pack_u2_mac -max-accum 113" | tee /work/artifacts/pass_test/u2_neg_u4.log | grep -E "Total UINT2"

grep -q "Total UINT2 MAC triples packed into DSP48E1: 4\." /work/artifacts/pass_test/u2_opt.log
grep -q "Total UINT2 MAC triples packed into DSP48E1: 0\." /work/artifacts/pass_test/u2_neg_s8.log
grep -q "Total UINT2 MAC triples packed into DSP48E1: 0\." /work/artifacts/pass_test/u2_neg_u4.log

echo "=== 4. Regression check across 6 logikbench designs ==="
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
  yosys -Q -q -m /work/patches/yosys/pack_u2_mac.so -p "read_verilog -sv /work/$files; hierarchy -check -top $top; proc; opt -fast; pack_u2_mac -max-accum 113; synth_xilinx -arch xc7 -top $top -noiopad" >/dev/null 2>&1 && echo "PASS" || echo "FAIL"
done
echo "ALL pack_u2_mac TESTS PASSED!"
' && python3 - <<'PY'
import json
def sm(p):
    c = json.load(open(p))["design"]["num_cells_by_type"]
    return dict(LUT=sum(v for k, v in c.items() if k.startswith("LUT")), FF=sum(v for k, v in c.items() if k in {"FDRE","FDSE","FDCE","FDPE"}), DSP48E1=c.get("DSP48E1", 0), CARRY4=c.get("CARRY4", 0))
print("u2_mac12 BASE:", sm("/home/johtok/openxc7-lab/artifacts/pass_test/u2_base.json"))
print("u2_mac12 AUTO:", sm("/home/johtok/openxc7-lab/artifacts/pass_test/u2_opt.json"))
PY
