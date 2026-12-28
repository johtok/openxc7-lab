#!/bin/sh
# Build an EBAZ4205 platform shell bitstream preserving EMIOENET0 + EMIOUART0.
# Usage: ./build_shell.sh <name> <design_id_hex>
set -eu
NAME=${1:-shell_mac_1}
DESIGN_ID=${2:-0xEB420001}
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
OUT="$ROOT/artifacts/shells/$NAME"
mkdir -p "$OUT"

podman run --rm --pull=never --network=none --cap-drop=all \
  --security-opt=no-new-privileges -v "$ROOT:/work:rw" \
  localhost/ebaz-openxc7:2026-11-28 sh -c "
set -eu
part=xc7z010clg400-1
db=\${PRJXRAY_DB_DIR}/zynq7
yosys -Q -q -p \"read_verilog -sv /work/hardware/wrapper/axil_test_regs.v /work/hardware/wrapper/ebaz_shell.v /work/benchmarks/micro/mac_int8_1.v; chparam -set DESIGN_ID 32'h${DESIGN_ID#0x} ebaz_shell; synth_xilinx -arch xc7 -top ebaz_shell; write_json /work/artifacts/shells/$NAME/top.json\"
nextpnr-xilinx --device \"\$part\" -o xdc=/work/hardware/wrapper/ebaz_shell.xdc -o fasm=/work/artifacts/shells/$NAME/top.fasm --report /work/artifacts/shells/$NAME/report.json --timing-allow-fail --json /work/artifacts/shells/$NAME/top.json
fasm2frames --part \"\$part\" --db-root \"\$db\" /work/artifacts/shells/$NAME/top.fasm > /work/artifacts/shells/$NAME/top.frames
xc7frames2bit --part_file \"\$db/\$part/part.yaml\" --part_name \"\$part\" --frm_file /work/artifacts/shells/$NAME/top.frames --output_file /work/artifacts/shells/$NAME/top.bit
"
python3 "$ROOT/hardware/fpga_load/bit2bin.py" "$OUT/top.bit" "$OUT/top.bin"
ls -lh "$OUT/top.bit" "$OUT/top.bin"
