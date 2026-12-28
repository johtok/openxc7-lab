#!/bin/sh
# Minimal 1-DSP48E1 reproducer for nextpnr-xilinx missing DSP48E1 internal/min-period timing arcs.
# On XC7Z010CLG400-1 (speed grade -1), DS187 specifies DSP48E1 Fmax <= 464 MHz (2.155 ns min period),
# yet nextpnr-xilinx reports ~982 MHz because the critical path ignores DSP48E1 internal/min-period arcs.
set -eu
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../../.." && pwd)
OUT="$ROOT/artifacts/nextpnr_repro"
mkdir -p "$OUT"

podman run --rm --pull=never --network=none -v "$ROOT:/work:rw" \
  localhost/ebaz-openxc7:2026-11-28 sh -eu -c '
echo "=== Tool versions ==="
yosys -V
nextpnr-xilinx --version 2>&1 | head -n 1

echo "=== Synthesize 1-DSP mac_int8_1 ==="
yosys -Q -p "read_verilog -sv /work/benchmarks/micro/wrappers.v /work/benchmarks/micro/mac_int8_1.v; synth_xilinx -arch xc7 -top wrap_mac_int8_1; write_json /work/artifacts/nextpnr_repro/mac1.json" >/dev/null

echo "=== Route with nextpnr-xilinx (xc7z010clg400-1, 100 MHz constraint) ==="
nextpnr-xilinx --device xc7z010clg400-1 \
  --json /work/artifacts/nextpnr_repro/mac1.json \
  -o xdc=/work/benchmarks/micro/ooc_harness.xdc \
  --freq 100 --seed 1 --timing-allow-fail \
  --report /work/artifacts/nextpnr_repro/report.json \
  > /work/artifacts/nextpnr_repro/nextpnr.log 2>&1
'

python3 - <<'PY'
import json
r = json.load(open("/home/johtok/openxc7-lab/artifacts/nextpnr_repro/report.json"))
dsp = r["utilization"].get("DSP48E1", {}).get("used", 0)
fmax_entry = next(iter(r["fmax"].items()))
clk, info = fmax_entry
cp = r.get("critical_paths", [{}])[0]
print(f"DSP48E1 used:       {dsp}")
print(f"Clock:              {clk}")
print(f"Reported Fmax:      {info['achieved']:.2f} MHz  (DS187 XC7Z010-1 ceiling: 464.00 MHz)")
print(f"Overestimate ratio: {info['achieved'] / 464.0:.2f}x")
print(f"Critical path from: {cp.get('from', '?')} -> to: {cp.get('to', '?')}")
if info["achieved"] > 464.0:
    print("CONFIRMED: Reported Fmax exceeds physical DSP48E1 silicon limit!")
PY
