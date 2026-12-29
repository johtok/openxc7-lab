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

## Takeaway
Our first Calyx run *was* badly set (16 duplicated shifters instead of 1 shared `std_srsh`!). Once properly configured with full `256b` `y_out` and exact `[-127, 127]` signed saturation:
- **Both `Amaranth OPT` (`2,912` LUTs, `-10.3%`) AND `Calyx OPT` (`3,100` LUTs, `-4.5%`) beat hand-written Verilog (`3,247` / `3,315` LUTs)** while also cutting **`~400` FFs**!
- **Best overall for `XC7Z010`:** **Amaranth HDL** (smallest LUTs, fastest iteration via Python -> RTLIL -> Yosys), with **Calyx `v0.7.1`** a very close second whenever we want a clean compiler IR target for `Allo`/PyTorch.
