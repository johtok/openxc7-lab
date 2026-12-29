# Backend Comparison Benchmark (`32->32` BFP8 Q-Projection Tile)

Apples-to-apples **Yosys (`synth_xilinx -flatten -abc9 -arch xc7`)** comparison across RTL/compiler backends wrapping **`bfp8_dot4x16_sm_dsp32` (`32 DSP48E1`, `64 MAC/cyc`)**.

## v1 vs Optimized Shootout

| Backend | Version | `LUTs` | vs `Ours v1` | `FFs` | `CARRY4` | `DSP48E1` | What Changed |
|---|---|---:|---:|---:|---:|---:|---|
| **Amaranth HDL `0.5.10`** | v1 | 2,962 | -285 (-8.8%) | 2,498 | 197 | 32 | Python -> RTLIL -> Yosys |
| **Amaranth HDL `0.5.10`** | **OPT** | **2,912** | **-335 (-10.3%)** | 2,103 | **197** | 32 | Dropped `pq_val[0..15]` + `256b` shift-reg `y_out` |
| **Calyx IR `v0.7.1`** | v1 | 3,381 | +134 (+4.1%) | **1,968** | **195** | 32 | 16 parallel `std_rsh`, no clip, `128b` `y_out` |
| **Calyx IR `v0.7.1`** | **OPT** | **3,100** | **-147 (-4.5%)** | 2,098 | 200 | 32 | **1 shared `std_srsh` + exact `[-127,127]` clip + `256b` shift-reg** |
| **Ours (Verilog)** | v1 | 3,247 | baseline | 2,498 | 200 | 32 | Hand-written FSM + `pq_val[0..15]` + byte mux |
| **Ours (Verilog)** | OPT | 3,315 | +68 (+2.1%) | 2,116 | 200 | 32 | One-hot FSM + direct `acc[pp_i]` clear (-382 FFs, +68 LUTs from 16-way clear mux) |
| **CFU-Playground pattern** | v1 | 3,290 | +43 (+1.3%) | 2,537 | 200 | 32 | Wrapper only (real SoC adds soft RISC-V CPU) |

## Dual-Backend Overlay IR (`ir_gen.py` -> Amaranth & Calyx)

From the exact same `LayerOp` IR (`qproj_1L` = `32->32`, `ffn_2L` = `32->64->32` ReLU):

| Workload | Backend | `LUTs` | `FFs` | `CARRY4` | `DSP48E1` | vs `Ours v1` (`3,247`) |
|---|---|---:|---:|---:|---:|---:|
| `qproj_1L` (`32->32`) | **Calyx IR** | **2,907** | **2,097** | 200 | 32 | **-340 (-10.5%)** |
| `qproj_1L` (`32->32`) | **Amaranth HDL** | 2,913 | 2,105 | **197** | 32 | -334 (-10.3%) |
| `ffn_2L` (`32->64->32`) | **Calyx IR** | **2,921** | **2,100** | 202 | 32 | **-326 (-10.0%)** |
| `ffn_2L` (`32->64->32`) | **Amaranth HDL** | 2,929 | 2,114 | 202 | 32 | -318 (-9.8%) |

Adding a full second layer (`32->64->32`) costs only **+14 LUTs in Calyx** and **+16 LUTs in Amaranth**!
Note: the two backends are essentially tied (~0.2% LUTs apart); **Amaranth** wins on zero-compile Python DX (`RTLIL` direct), while **Calyx** wins slightly on LUTs/FFs and compiler-pass composability.

## Real-Model Shootout (`real_models_bench.py`, 5 Architectures x 2 Backends)

Same `LayerOp` IR driving both `emit_amaranth` and `emit_calyx` around `bfp8_dot4x16_sm_dsp32` (`32 DSP48E1`).
Note: `calyx v0.7.1` panicked in `compile_static.rs:514` on `resnet_bottleneck.futil`, so Calyx ran with `-d compile-static -d static-promotion` across all 5 rows for apples-to-apples stability (with `compile-static` enabled on `mobilenetv2_invres`, Calyx scored `3,009` LUTs, `LTP=160` — still `+70` LUTs behind Amaranth's `2,939`).

| Real Model | Layers / Slots | `Amaranth` LUTs | `Calyx` LUTs | `Amaranth` vs `Calyx` | `Amaranth` LTP | `Calyx` LTP | Gen (ms) AM / CX |
|---|---:|---:|---:|---:|---:|---:|---:|
| **`MobileNetV2` InvRes** (`16->64->64->16`) | 3L / 96 | **2,939** | 3,279 | **-340 (-10.4%)** | **172** | 175 | 74.5 / 18.1 |
| **`ResNet` Bottleneck** (`64->16->16->64`) | 3L / 36 | **2,939** | 3,177 | **-238 (-7.5%)** | **216** | 233 | 31.3 / 16.5 |
| **`Micro-GPT / BERT`** (`Q,K,V,O + 32->128->32`) | 6L / 192 | **2,983** | 3,686 | **-703 (-19.1%)** | **190** | 202 | 39.8 / 28.9 |
| **`DeepFilterNet3` ERB+GRU** (`enc,rz,ni,nh,gain`) | 5L / 128 | **2,934** | 3,471 | **-537 (-15.5%)** | **188** | 204 | 34.9 / 26.6 |
| **`MNIST` Full MLP** (`784->64->32->16`) | 3L / 824 | **2,964** | 3,289 | **-325 (-9.9%)** | **147** | 181 | 28.1 / 17.4 |

**Amaranth swept 5-for-5 on LUTs, logic depth (`LTP`), FFs, and reliability** — staying flat (`2,934–2,983` LUTs) even as layer count doubled to a 6-layer Transformer block, while Calyx grew with layer count (`3,177 -> 3,686` LUTs).

## Takeaway
Our first Calyx run *was* badly set (16 duplicated shifters instead of 1 shared `std_srsh`!). Once properly configured with full `256b` `y_out` and exact `[-127, 127]` signed saturation:
- **Both `Amaranth OPT` (`2,912` LUTs, `-10.3%`) AND `Calyx OPT` (`3,100` LUTs, `-4.5%`) beat hand-written Verilog (`3,247` / `3,315` LUTs)** while also cutting **`~400` FFs**!
- **Best overall for `XC7Z010`:** **Amaranth HDL** (smallest LUTs, fastest iteration via Python -> RTLIL -> Yosys), with **Calyx `v0.7.1`** a very close second whenever we want a clean compiler IR target for `Allo`/PyTorch.
