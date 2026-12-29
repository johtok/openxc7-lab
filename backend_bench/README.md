# Backend Comparison Benchmark (`32->32` BFP8 Q-Projection Tile)

Apples-to-apples **Yosys (`synth_xilinx -flatten -abc9 -arch xc7`)** comparison across four RTL/compiler backends, each wrapping our exact production **`bfp8_dot4x16_sm_dsp32` (`32 DSP48E1`, `64 MAC/cyc`)** primitive.

| Backend | Source / Flow | `LUTs` | vs Ours | `FFs` | `CARRY4` | `DSP48E1` | Install / Friction |
|---|---|---:|---:|---:|---:|---:|---|
| **Amaranth HDL `0.5.10`** | `amaranth/gen_qproj.py` -> RTLIL -> Yosys | **2,962** | **-285 (-8.8%)** | 2,498 | **197** | 32 | `pip install amaranth` (~2s), emits clean RTLIL directly |
| **Ours (Hand-written Verilog)** | `ours/qproj_ours.v` -> Yosys | 3,247 | baseline | 2,498 | 200 | 32 | Zero deps, full control, repetitive FSM boilerplate |
| **CFU-Playground pattern** | `cfu/qproj_cfu.v` -> Yosys | 3,290 | +43 (+1.3%) | 2,537 | 200 | 32 | Tiny wrapper, but full CFU SoC adds soft CPU (~1.5-2.5k LUTs; EBAZ4205 already has dual hard ARM A9!) |
| **Calyx IR `v0.7.1`** | `calyx/qproj_calyx.futil` -> SV -> Yosys | 3,381 | +134 (+4.1%) | **1,968** | **195** | 32 | Rust build 1m39s (26 MB repo); had to strip `$fatal`/`$error` assertions before Yosys; best IR target for `Allo`/PyTorch |

## Key Notes
- **Fairness caveat:** `qproj_calyx.futil` used 16 parallel `std_rsh(24)` + `std_slice(24,8)` lanes (without the 16-cycle serialized `PH_POST` mux and signed saturation clamp) and output `128b` (1 group register) vs `256b` (2 groups) in `ours`/`amaranth`/`cfu` — which accounts for its lower FF count (`1,968` vs `2,498`). Even unserialized, **Calyx's control overhead is remarkably tiny (`+4.1%` LUTs)** when wrapping `bfp8_dot4x16_sm_dsp32` as a black-box primitive!
- **Winner for `XC7Z010` (`17,600` LUTs):** **Amaranth HDL** for building new tight overlays cleanly in Python (**`-8.8%` LUTs vs hand-written Verilog!**), paired with **Calyx** if we later want an automated `PyTorch -> Allo -> Calyx -> Verilog` compiler frontend.
- **Why not `CFU-Playground` directly:** EBAZ4205 already has hard dual ARM Cortex-A9 cores + PS7 HP0/HP1 DMA; spending soft-core LUTs on VexRiscv hurts density on `XC7Z010`.
