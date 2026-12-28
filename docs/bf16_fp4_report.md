# `BF16` (`E8M7`) & `FP4 / MXFP4` (`E2M1`) Report — OpenXC7-Lab (`XC7Z010CLG400-1`)

All 5 phases of the converged Round 4 architecture are complete, formally verified, routed through OpenXC7, and tested on live **EBAZ4205** silicon (`SLCR`-unlocked `FCLK0` with `rb == ctrl` readback checks).

## Phase 1 — Core RTL Primitives & Formal Verification
- [fp_ref.py](file:///home/johtok/openxc7-lab/onnx_fp/fp_ref.py) — frozen bit-exact golden reference (`E2M1 × E2M1` scaled `×4 ∈ [-144, +144]`, `MXFP4` block dot product, `BF16` FTZ/RNE, 2-lane DSP48E1 unsigned `8×8` mantissa packing).
- [fp4_e2m1_mul.v](file:///home/johtok/openxc7-lab/rtl/fp/fp4_e2m1_mul.v) — zero-DSP exact `E2M1 × E2M1` → signed 9-bit `Q4.2`. **`iverilog`: `256/256` exact (`err=0`).**
- [mxfp4_dot_blk.v](file:///home/johtok/openxc7-lab/rtl/fp/mxfp4_dot_blk.v) — pipelined `B=16` `MXFP4` block dot product (zero barrel shifters inside the MAC tree).
- [bf16_mul_2lane_dsp.v](file:///home/johtok/openxc7-lab/rtl/fp/bf16_mul_2lane_dsp.v) — exact `2×` `BF16` mantissa packing in ONE `DSP48E1` (`A={1'b0, a1, 8'b0, a0}`, `B={10'b0, b}`). **`Bitwuzla SMT`: `UNSAT` in `0.75 ms` across ALL `2^24` triples; `iverilog`: `200/200` exact (`err=0`).**

## Phase 2 — Non-BNN Continuous `16→16→4` MLP Serving & Training
Benchmark ([quantize_and_train_fp.py](file:///home/johtok/openxc7-lab/onnx_fp/quantize_and_train_fp.py), Gaussian clusters `σ=0.95`, `240` train / `120` test, ReLU hidden layer, MSE loss):

| Mode | Serving Accuracy (PTQ) | Training Accuracy (20 ep, `BF16` master) | Notes |
| --- | ---: | ---: | --- |
| `fp32` | 93.3% | 93.3% | Host reference |
| **`bf16`** | **93.3%** (0.0% loss) | **92.5%** | Full FP32 exponent range |
| **`mxfp4_b16` / `mxfp4_rne`** | **92.5%** (−0.8% loss) | **93.3%** | Matches FP32! |
| `mxfp4_b32` | 92.5% | — | OCP block size 32 |
| `mxfp4_sr` | — | 92.5% | Unbiased stochastic rounding |
| **`mxfp4_dfa_sr`** | — | **91.7%** | Direct Feedback Alignment (**no `W^T` transpose!**) |

## Phase 3 — Extended CLI (`runner/openxc7_ml.py`)
- Added `--dtype {int2,int4,int8,fp4,mxfp4,bf16}` and `--block-size {16,32}` to `plan` / `compile`.
- Added `verify-fp` (runs Bitwuzla SMT + exhaustive `iverilog` checks — verified PASS end-to-end).
- Added `train-sim` (runs continuous non-BNN serving/training benchmark).

## Phase 4 — Live EBAZ4205 Silicon Verification (`SLCR`-Verified)

| Shell | Format / Parallelism | Utilization | STA `Fmax` | Live Silicon `Fmax` | Live Throughput | Cliff |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| **`ebaz_gpio_bf16_mac`** | `160` `BF16` mults/cyc (`2×` packed) | `LUT=1,087 (6.2%)`, `FF=2,758`, **`DSP=80/80`** | `268.02 MHz*` | **`177.78 MHz`** (`0xE3FFC733`) | **`28.44 G-mult/s`** | `200.00 MHz` |
| **`ebaz_gpio_mxfp4_mac`** | `256` `MXFP4` MACs/cyc (`16×B=16`) | `FF=1,814`, `C4=1,778`, **`DSP=0`** | `98.67 MHz` | **`100.00 MHz`** (`0xDAA46C33`) | **`51.20 GOP/s`** | `114.29 MHz` |

- Pure-fabric `MXFP4` STA (`98.67 MHz`) matched live silicon (`100.00 MHz`) within **`1.3%`**!
- `BF16` 2-lane DSP array leaves **`93.8%` of LUTs free** while doubling `DSP48E1` mantissa throughput from `80 → 160` mults/cycle.
