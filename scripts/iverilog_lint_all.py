#!/usr/bin/env python3
"""Fast (<1s) Icarus Verilog lint/elaboration check across all production overlays."""
from __future__ import annotations
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STUBS = """
module BUFG(input I, output O); assign O = I; endmodule
module IOBUF(input I, input T, output O, inout IO); assign O = IO; assign IO = T ? 1'bz : I; endmodule
module PS7(
  output [3:0] FCLKCLK, output [3:0] FCLKRESETN, output MAXIGP0ARESETN, output [11:0] MAXIGP0WID, output MAXIGP0WLAST, input SAXIGP0ACLK, input SAXIGP1ACLK,
  input MAXIGP0ACLK, output [11:0] MAXIGP0AWID, output [31:0] MAXIGP0AWADDR, output MAXIGP0AWVALID, input MAXIGP0AWREADY,
  output [31:0] MAXIGP0WDATA, output [3:0] MAXIGP0WSTRB, output MAXIGP0WVALID, input MAXIGP0WREADY,
  input [11:0] MAXIGP0BID, input [1:0] MAXIGP0BRESP, input MAXIGP0BVALID, output MAXIGP0BREADY,
  output [11:0] MAXIGP0ARID, output [31:0] MAXIGP0ARADDR, output MAXIGP0ARVALID, input MAXIGP0ARREADY,
  input [11:0] MAXIGP0RID, input [31:0] MAXIGP0RDATA, input [1:0] MAXIGP0RRESP, input MAXIGP0RLAST, input MAXIGP0RVALID, output MAXIGP0RREADY,
  input SAXIHP0ACLK, input [5:0] SAXIHP0AWID, input [31:0] SAXIHP0AWADDR, input [3:0] SAXIHP0AWLEN, input [2:0] SAXIHP0AWSIZE, input [1:0] SAXIHP0AWBURST, input [1:0] SAXIHP0AWLOCK, input [3:0] SAXIHP0AWCACHE, input [2:0] SAXIHP0AWPROT, input [3:0] SAXIHP0AWQOS, input SAXIHP0AWVALID, output SAXIHP0AWREADY,
  input [5:0] SAXIHP0WID, input [63:0] SAXIHP0WDATA, input [7:0] SAXIHP0WSTRB, input [0:0] SAXIHP0WLAST, input SAXIHP0WVALID, output SAXIHP0WREADY,
  output [5:0] SAXIHP0BID, output [1:0] SAXIHP0BRESP, output SAXIHP0BVALID, input SAXIHP0BREADY,
  input [5:0] SAXIHP0ARID, input [31:0] SAXIHP0ARADDR, input [3:0] SAXIHP0ARLEN, input [2:0] SAXIHP0ARSIZE, input [1:0] SAXIHP0ARBURST, input [1:0] SAXIHP0ARLOCK, input [3:0] SAXIHP0ARCACHE, input [2:0] SAXIHP0ARPROT, input [3:0] SAXIHP0ARQOS, input SAXIHP0ARVALID, output SAXIHP0ARREADY,
  output [63:0] SAXIHP0RDATA, output [1:0] SAXIHP0RRESP, output SAXIHP0RLAST, output SAXIHP0RVALID, input SAXIHP0RREADY,
  input SAXIHP1ACLK, input [5:0] SAXIHP1ARID, input [31:0] SAXIHP1ARADDR, input [3:0] SAXIHP1ARLEN, input [2:0] SAXIHP1ARSIZE, input [1:0] SAXIHP1ARBURST, input [1:0] SAXIHP1ARLOCK, input [3:0] SAXIHP1ARCACHE, input [2:0] SAXIHP1ARPROT, input [3:0] SAXIHP1ARQOS, input SAXIHP1ARVALID, output SAXIHP1ARREADY,
  output [63:0] SAXIHP1RDATA, output [1:0] SAXIHP1RRESP, output SAXIHP1RLAST, output SAXIHP1RVALID, input SAXIHP1RREADY,
  input [5:0] SAXIHP1AWID, input [31:0] SAXIHP1AWADDR, input [3:0] SAXIHP1AWLEN, input [2:0] SAXIHP1AWSIZE, input [1:0] SAXIHP1AWBURST, input [1:0] SAXIHP1AWLOCK, input [3:0] SAXIHP1AWCACHE, input [2:0] SAXIHP1AWPROT, input [3:0] SAXIHP1AWQOS, input SAXIHP1AWVALID, input SAXIHP1WVALID, input SAXIHP1BREADY,
  input EMIOUART1RX, output EMIOUART1TX,
  input EMIOENET0GMIIRXCLK, input EMIOENET0GMIITXCLK, input EMIOENET0GMIIRXDV, input [7:0] EMIOENET0GMIIRXD, input EMIOENET0GMIIRXER, input EMIOENET0GMIICOL, input EMIOENET0GMIICRS, output [7:0] EMIOENET0GMIITXD, output EMIOENET0GMIITXEN, input EMIOENET0MDIOI, output EMIOENET0MDIOO, output EMIOENET0MDIOTN, output EMIOENET0MDIOMDC,
  input [63:0] EMIOGPIOI, output [63:0] EMIOGPIOO, output [63:0] EMIOGPIOTN
);
endmodule
"""

COMMON = [
    str(ROOT / "rtl/fp/bf16_mul_2lane_dsp.v"),
    str(ROOT / "rtl/fp/bfp8_dot4x16_sm_dsp32.v"),
]

OVERLAYS = [
    "hardware/wrapper/ebaz_hp01_bfp8_cnn_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_rgb_cnn_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_lstm_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_dfn3_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_dfn3_df5.v",
    "hardware/wrapper/ebaz_hp01_bfp8_vit_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_vit_ffn_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bfp8_train_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bf16_mlp_dsp32.v",
    "hardware/wrapper/ebaz_hp01_bf16_mnist.v",
    "hardware/wrapper/ebaz_hp01_fp32_mlp_dsp32.v",
    "hardware/wrapper/ebaz_hp01_fp32_mnist.v",
]


def main() -> int:
    failed = 0
    with tempfile.NamedTemporaryFile("w", suffix=".v", delete=False) as tf:
        tf.write(STUBS)
        stubs = tf.name
    try:
        for rel in OVERLAYS:
            path = str(ROOT / rel)
            p = subprocess.run(
                ["iverilog", "-g2012", "-t", "null", stubs, *COMMON, path],
                capture_output=True, text=True,
            )
            out = (p.stdout + p.stderr).strip()
            if p.returncode != 0 or out:
                print(f"[FAIL] {rel}\n{out}")
                failed += 1
            else:
                print(f"[OK]   {rel}")
    finally:
        Path(stubs).unlink(missing_ok=True)
    print(f"\n{len(OVERLAYS) - failed}/{len(OVERLAYS)} overlays passed iverilog lint.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
