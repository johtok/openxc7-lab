# Round 5 — 10 New Quantized ML Workloads, BRAM Streaming Harness & `nextpnr-xilinx` Patch Specs

All 4 requested items prepared, verified in `iverilog 12.0`, synthesized in Yosys `0.52` (`synth_xilinx -arch xc7 -noiopad`), and staged.

## 10 New Quantized ML Workloads ([ml_workloads_10.v](../benchmarks/ml/ml_workloads_10.v))

| # | Module | Description | Sim | `DSP48E1` | `LUT` | `C4` | `FF` |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: |
| 1 | `ml_kws_conv1d` | Keyword-spotting 1D-CNN (8-tap `INT4×INT4` + bias + ReLU) | **PASS** (`20`) | `0` | `543` | `3` | `12` |
| 2 | `ml_attn_score` | Tiny 2-head Transformer `Q·K^T` (`d_k=4`, `INT4×INT4`) | **PASS** (`10, 5`) | `0` | `404` | `6` | `20` |
| 3 | `ml_softmax_pwl` | Piecewise-linear Softmax (`4`-lane `INT8`) | **PASS** (`128`) | `0` | `77` | `11` | `32` |
| 4 | `ml_layernorm_int` | Integer LayerNorm / mean-center (`4`-lane `INT8`) | **PASS** (`-15..15`) | `0` | `67` | `15` | `36` |
| 5 | `ml_dwconv3x3` | Depthwise `3×3` Conv2D PE (`UINT4×INT4` + ReLU) | **PASS** (`45`) | `9` | `11` | `0` | `12` |
| 6 | `ml_pwconv1x1` | Pointwise `1×1` Conv2D (`4→4`, `UINT2×INT2`) | **PASS** (`7, -7`) | `0` | `228` | `8` | `28` |
| 7 | `ml_gru_gate` | Quantized GRU update/reset gate (`INT4` hard-sigmoid) | **PASS** (`2`) | `2` | `7` | `2` | `6` |
| 8 | `ml_mlp_requant` | Fused `INT32→INT8` requantization + clip | **PASS** (`127`) | `0` | `159` | `12` | `8` |
| 9 | `ml_maxpool2x2` | Streaming `2×2` MaxPool (`INT8` tree) | **PASS** (`34`) | `0` | `43` | `3` | `8` |
| 10 | `ml_bnn_xnor_pop16` | `16`-input BNN XNOR-popcount + sign activation | **PASS** (`8, 1`) | `0` | `34` | `2` | `6` |

## BRAM Streaming Harness ([bram_stream_harness.v](../hardware/wrapper/bram_stream_harness.v))
- Consistent register map (`0x00` ID, `0x04` Ver, `0x08` Ctrl, `0x0C` Status, `0x10/14` Cycle Counter, `0x18` Input stream write, `0x1C` Checksum).
- **`iverilog` verified:** 16-word stream exact (`CYC=16`, `CRC=0xF002100B`).
- **Yosys `0.52`:** `246 LUT`, `20 CARRY4`, `146 FF`, `44` distributed RAM (`0 DSP48E1`).

## Isolated `nextpnr-xilinx` Patch Specs ([openxc7_lab_nextpnr_fixes.md](../patches/nextpnr/openxc7_lab_nextpnr_fixes.md))
1. Skip `HeAP` `iter #1` strict legalisation when `spread_wl > 10 * solved_wl` (`~34%` faster HeAP).
2. Optional `--placer-heap-spectral-init <json>` seed using `k=4` Fiedler regions (`−69.8%` 4-way cut on `bnn12k`).
3. `DSP48E1` `MREG=0` timing arcs + DS187 ceiling warning (`464 MHz` `M1P1`, `200 MHz` `M0P1`).

## Git Checkpoint
All files are staged cleanly and ready to commit once you set your git identity:
```sh
git -C /home/johtok/openxc7-lab config user.name "Your Name"
git -C /home/johtok/openxc7-lab config user.email "you@example.com"
git -C /home/johtok/openxc7-lab commit -m "OpenXC7 Lab: 12 Yosys passes, egglog v4, spectral analysis, 10 ML workloads, live EBAZ4205 silicon verification"
```
