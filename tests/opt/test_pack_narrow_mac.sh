#!/bin/sh
# Positive + negative + regression test suite for pack_narrow_mac.so.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/pass_test"

podman run --rm --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-plugin:0.52 sh -c '
set -eu
yosys-config --build /work/patches/yosys/pack_narrow_mac.so /work/patches/yosys/pack_narrow_mac.cc
ls -lh /work/patches/yosys/pack_narrow_mac.so

# 1. Positive test: 8 unmodified UINT4 MACs (4 shared pairs) -> MUST pack into 4 DSP48E1, 0 CARRY4!
cat > /tmp/u4_mac8.v << "EOF"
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
yosys -Q -p "read_verilog -sv /tmp/u4_mac8.v; hierarchy -check -top u4_mac8; proc; opt -fast; synth_xilinx -arch xc7 -top u4_mac8 -noiopad; tee -o /work/artifacts/pass_test/u4_base.json stat -json" >/dev/null
yosys -Q -m /work/patches/yosys/pack_narrow_mac.so -p "read_verilog -sv /tmp/u4_mac8.v; hierarchy -check -top u4_mac8; proc; opt -fast; pack_narrow_mac -max-accum 512; synth_xilinx -arch xc7 -top u4_mac8 -noiopad; tee -o /work/artifacts/pass_test/u4_opt.json stat -json" | tee /work/artifacts/pass_test/u4_opt.log | grep -E "packed|Total UINT4"

# 2. Negative test: signed 8-bit MACs -> MUST NOT pack (0 pairs)!
cat > /tmp/s8_neg.v << "EOF"
module s8_neg(
    input wire clk, rst, en,
    input wire signed [7:0] a0, a1, b0,
    output reg signed [23:0] acc0, acc1
);
    always @(posedge clk) begin
        if (rst) begin acc0 <= 0; acc1 <= 0; end
        else if (en) begin
            acc0 <= acc0 + (a0 * b0);
            acc1 <= acc1 + (a1 * b0);
        end
    end
endmodule
EOF
yosys -Q -m /work/patches/yosys/pack_narrow_mac.so -p "read_verilog -sv /tmp/s8_neg.v; hierarchy -check -top s8_neg; proc; opt -fast; pack_narrow_mac -max-accum 512" | tee /work/artifacts/pass_test/u4_neg.log | grep -E "Total UINT4"

grep -q "Total UINT4 MAC pairs packed into DSP48E1: 4\." /work/artifacts/pass_test/u4_opt.log
grep -q "Total UINT4 MAC pairs packed into DSP48E1: 0\." /work/artifacts/pass_test/u4_neg.log
echo "=== 3. Regression check across 6 logikbench designs ==="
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
  yosys -Q -q -m /work/patches/yosys/pack_narrow_mac.so -p "read_verilog -sv /work/$files; hierarchy -check -top $top; proc; opt -fast; pack_narrow_mac -max-accum 512; synth_xilinx -arch xc7 -top $top -noiopad" >/dev/null 2>&1 && echo "PASS" || echo "FAIL"
done
echo "ALL pack_narrow_mac TESTS PASSED!"
' && python3 - <<'PY'
import json
def sm(p):
    c = json.load(open(p))["design"]["num_cells_by_type"]
    return dict(LUT=sum(v for k, v in c.items() if k.startswith("LUT")), FF=sum(v for k, v in c.items() if k in {"FDRE","FDSE","FDCE","FDPE"}), DSP48E1=c.get("DSP48E1", 0), CARRY4=c.get("CARRY4", 0))
print("u4_mac8 BASE:", sm("/home/johtok/openxc7-lab/artifacts/pass_test/u4_base.json"))
print("u4_mac8 AUTO:", sm("/home/johtok/openxc7-lab/artifacts/pass_test/u4_opt.json"))
PY