# ONNX-to-Silicon QNN & Real `egglog` RTLIL Rewriter

Two landmark milestones executed back-to-back with zero Vivado and zero upstream dependency:

## 1. End-to-End ONNX → OpenXC7 → Live `XC7Z010CLG400-1` Silicon
- **Model:** [qnn_digits.onnx](../onnx_qnn/qnn_digits.onnx) (`5,152` bytes, `opset 17`, validated by `onnx.checker.check_model`) trained on `sklearn.datasets.load_digits` (1,797 real handwritten 8×8 digits) via [train_and_export.py](../onnx_qnn/train_and_export.py).
  - Graph: `MatMul → Add → Relu → Div → Clip → MatMul → Add → ArgMax` (`64 → 15 → 10`).
  - Precision: `UINT2` activations (`[0..3]`), signed `INT2` weights (`[-2..1]`).
  - Accuracy: **83.09% train (`1194/1437`), 82.22% held-out test (`296/360`)**.
- **Compiler:** [onnx_to_verilog.py](../onnx_qnn/onnx_to_verilog.py) parses `qnn_digits.onnx` directly and emits pragma-free [qnn_accel.v](../onnx_qnn/qnn_accel.v) (`1,394` lines) + [ebaz_gpio_qnn.v](../hardware/wrapper/ebaz_gpio_qnn.v) (16 held-out test digits in ROM, `EMIOGPIO` bank 2 interface).
- **Build (`Yosys 0.52` + `nextpnr-xilinx 7077312a` + `prjxray`):**
  - `SLICE_LUTX = 1,352` (**7.7%**), `SLICE_FFX = 282` (**0.8%**), `DSP48E1 = 0`, `CARRY4 = 113`, `Fmax = 33.01 MHz`.
  - Total compile + P&R + bitstream: `68s`.
- **Live silicon verification (`ebaz`, `192.168.50.100`):**
  - Reloaded in **`32.91 ms`** (`state=operating`, `SUCCESS: gateway reachable, watchdog disarmed`).
  - **`PHYSICAL SILICON vs ONNX GOLDEN: 16/16 EXACT MATCH!`** — every single `pred_class` (`0..9`) and 16-bit `logit_sig` (including the 2-bit model's own `#10: 1→8` and `#11: 2→3` predictions) matched ONNX bit-for-bit!
- **Compiler insight uncovered for `xilinx_dsp_pack` v3:**
  - In activation-broadcast MLPs (`cur_pix * w1_j`), the *shared* operand is unsigned (`UINT2`) and the *lanes* are signed (`INT2`) — the transpose of weight-shared convolutions (`a_j * w_s4`). Adding offset-binary bias `u_j = w_j + 2` (1 inverter per lane + one shared `sum_x` register) packs Layer 1 (`15` MACs) into **5 `DSP48E1`** and Layer 2 (`10` MACs) into **4 `DSP48E1`** (**9 DSP48E1 total, 0 `CARRY4`**!).

## 2. Real `egglog` Equality-Saturation Rewriter Over Yosys RTLIL JSON
- **Implementation:** [rtlil_egglog.py](../egglog_pass/rtlil_egglog.py) using the real `egglog` Python/Rust e-graph engine with `@method(cost=...)`.
- **Real RTLIL ingestion:** reads `artifacts/pass_test/pre.json` directly from Yosys `write_json` and identifies all 4 real shared-operand `$mul + $mul -> $add` pairs.
- **Verified `eg.run(4)` + cost-driven extractions (4/4 PASS):**
  - `commuted_shared_mul` (`(b0*a0) + (a1*b0)`) → `Arith.factor_mul(a0, a1, b0)` (`2 DSP → 1 DSP`)
  - `pair_u4_mac` → `Arith.pack2_u4(a0, a1, b)` (`2 MAC → 1 DSP48E1, 0 CARRY4`)
  - `triple_u2_mac` → `Arith.pack3_u2(a0, a1, a2, b)` (`3 MAC → 1 DSP48E1, 0 CARRY4`)
  - `pair_relu_u4xs4` → `Arith.pack2_u4s4(a0, a1, w_s4)` (`2 MAC → 1 DSP48E1, +1-bit borrow corr`)

## 3. `xilinx_dsp_pack` v3 — Offset-Binary Activation-Broadcast Packing (SILICON-VERIFIED!)
- **Z3 proofs (15/15 `UNSAT` total):** [smt_verify_offset_pack.py](../tests/smt_verify_offset_pack.py) proves `{~w[1], w[0]} == w + 2` (`3.9 ms`) and `pack3_offset_u2_bcast` (`k=10, T<=113`, `146.2 ms`).
- **Unmodified `qnn_accel.v` auto-packed (`-offset-bcast -max-accum 80`):** **`8 DSP48E1` (`24/25` signed `INT2`-weight MACs packed 3×, `est_dsps_saved=16, est_carry4_overhead=0`)**.
- **Resource comparison (`XC7Z010CLG400-1`):** `SLICE_FFX` dropped **`282 → 86 (-69.5%!)`**, `SLICE_LUTX = 1,411` (vs `1,352`), `DSP48E1 = 8` (vs `0`), `CARRY4 = 125`, `Fmax = 27.47 MHz`.
- **Live silicon (`ebaz`, reloaded in `32.97 ms`, watchdog disarmed):** **`PACKED 8-DSP SILICON vs ONNX GOLDEN: 16/16 EXACT MATCH!`**
