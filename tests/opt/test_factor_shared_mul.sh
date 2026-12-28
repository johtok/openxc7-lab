#!/bin/sh
# Positive + negative (fanout-safety) test suite for factor_shared_mul.so.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
mkdir -p "$ROOT/artifacts/pass_test"

podman run --rm --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-yosys-plugin:0.52 sh -c '
set -eu
yosys-config --build /work/patches/yosys/factor_shared_mul.so /work/patches/yosys/factor_shared_mul.cc

# 1. Positive test: unmodified pair_mul_comb_8.v (4/4 pairs MUST factor -> 4 DSP)
yosys -Q -m /work/patches/yosys/factor_shared_mul.so -p \
  "read_verilog -sv /work/benchmarks/micro/pair_mul_comb_8.v; hierarchy -check -top pair_mul_comb_8; proc; opt -fast; factor_shared_mul; synth_xilinx -arch xc7 -top pair_mul_comb_8 -noiopad; tee -o /work/artifacts/pass_test/pos_stat.json stat -json" \
  | tee /work/artifacts/pass_test/pos.log | grep -E "factored:|rewrote"

# 2. Negative test: intermediate product p0 is also an output port -> MUST NOT factor!
cat > /tmp/fanout_neg.v << "EOF"
module fanout_neg(
    input  wire signed [7:0]  a0, a1, b,
    output wire signed [15:0] p0_tap,
    output wire signed [16:0] sum_out
);
    wire signed [15:0] p0 = a0 * b;
    wire signed [15:0] p1 = a1 * b;
    assign p0_tap  = p0;
    assign sum_out = p0 + p1;
endmodule
EOF
yosys -Q -m /work/patches/yosys/factor_shared_mul.so -p \
  "read_verilog -sv /tmp/fanout_neg.v; hierarchy -check -top fanout_neg; proc; opt -fast; factor_shared_mul" \
  | tee /work/artifacts/pass_test/neg.log | grep -E "factored:|rewrote"

grep -q "Total shared-operand \$mul pairs factored: 4\." /work/artifacts/pass_test/pos.log
grep -q "Total shared-operand \$mul pairs factored: 0\." /work/artifacts/pass_test/neg.log
echo "ALL factor_shared_mul TESTS PASSED!"
'
