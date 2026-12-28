# Round 2 — 30 New Ideas & Top-5 Execution Report

All 5 selected items from Round 2 executed and verified on real tools and live `EBAZ4205` (`XC7Z010CLG400-1`) silicon (`IO_PLL = 1600.0 MHz`, stock `50.00 MHz` restored after every sweep).

## Top-5 Verified Results

| # | Deliverable | Measured Result |
| --- | --- | --- |
| **#1** | Live silicon `FCLK0` shmoo on `ebaz_gpio_u2_240mac` (`80/80 DSP48E1`, `240 MAC/cycle`) | **`0xDA1A4DB3 === 0xDA1A4DB0` exact**, **PASS `133.33 MHz` → `32.0 GMAC/s` (`64.0 GOP/s`)**; cliff at `160.00 MHz` (`0xD739BDB3`) vs `nextpnr` estimate `360.49 MHz` (missing `MREG=0` arcs) |
| **#2** | [ebaz_gpio_qnn_4x.v](../hardware/wrapper/ebaz_gpio_qnn_4x.v) (`4×` parallel `qnn_digits.onnx`, `32 DSP48E1`, `5,636 LUT`, `344 FF`, `500 C4`) | Built in **`25.8s`**, **`0xA4C97303 === 0xA4C97300` exact (`7.46s`, reload `32.90 ms`)**, **shmoo PASS `160.00 MHz` → `7.90M inf/s` (`74.0×` vs Ryzen AI 7 350 single-thread `ONNX Runtime`!)**; cliff at `200.00 MHz` (`0xA4C97343`) |
| **#3** | Real-RTL test of [pack_popcount_lut6.cc](../patches/yosys/pack_popcount_lut6.cc) on `lb_koios_red` and `bnn_xnor_2048mac.v` | `0` matched (`0` false positives; `bnn_xnor_2048mac.v` uses 4-input `s4` groups, confirming the next generalization target is `pop4/pop5` + 3:2 compressor chains) |
| **#4** | [bitwuzla_verify_all.py](../tests/bitwuzla_verify_all.py) independent second-solver cross-check | **`8/8` Z3-synthesized `DSP48E1` layouts cross-proven `UNSAT` by `Bitwuzla` in `30.4 ms` total** (`~50×` faster than Z3 on `UINT5×5`/`UINT6×6`) |
| **#5** | [silicon_soak_test.py](../tests/hw/silicon_soak_test.py) alternating live PL reload soak test | **`20/20 PASS`** (`MAC_80DSP ↔ QNN_8DSP`), reload `32.96–37.12 ms`, wall `136.3s`, zero hangs or watchdog trips |

## Live Silicon `FCLK0` Shmoo: `ebaz_gpio_qnn_4x` (`32 DSP48E1`)

| `DIV=(d0,d1)` | `FCLK0` (MHz) | Observed | Result | Throughput |
| --- | ---: | --- | --- | ---: |
| `(16,4)` | `25.00` | `0xA4C97303` | **PASS** | `1.23M inf/s` |
| `(12,4)` | `33.33` | `0xA4C97303` | **PASS** | `1.65M inf/s` |
| `(10,4)` | `40.00` | `0xA4C97303` | **PASS** | `1.98M inf/s` |
| `(8,4)` | `50.00` | `0xA4C97303` | **PASS** | `2.47M inf/s` |
| `(6,4)` | `66.67` | `0xA4C97303` | **PASS** | `3.29M inf/s` |
| `(5,4)` | `80.00` | `0xA4C97303` | **PASS** | `3.95M inf/s` |
| `(4,4)` | `100.00` | `0xA4C97303` | **PASS** | `4.94M inf/s` |
| `(7,2)` | `114.29` | `0xA4C97303` | **PASS** | `5.64M inf/s` |
| `(6,2)` | `133.33` | `0xA4C97303` | **PASS** | `6.58M inf/s` |
| **`(5,2)`** | **`160.00`** | **`0xA4C97303`** | **PASS** | **`7.90M inf/s` (`74.0×` vs ORT)** |
| `(4,2)` | `200.00` | `0xA4C97343` | FAIL | timing cliff |

## 30 Brand-New Ideas (Round 2 Backlog)

### Silicon Validation & Scaling (1–6)
1. Live silicon `FCLK0` `Fmax` shmoo on `ebaz_gpio_u2_240mac` (`80/80 DSP48E1`, `240 MAC/cycle`) *(Done — #1)*
2. `4×` parallel `qnn_digits.onnx` (`ebaz_gpio_qnn_4x`, `32 DSP48E1`) live silicon shmoo *(Done — #2)*
3. `8×` / `10×` parallel `qnn_digits.onnx` filling all `80 DSP48E1` on `XC7Z010` (~`16–20M inf/s`)
4. `20`-cycle alternating live PL reload soak test (`MAC_80DSP ↔ QNN_8DSP`) *(Done — #5)*
5. Live `FCLK0` shmoo on `ebaz_gpio_u1_400mac` (`80/80 DSP48E1`, `400 MAC/cycle`)
6. `XC7Z020` (`220 DSP48E1`, `53,200 LUT`) scaling projection and build check (`>10 TOP/s` BNN target)

### Yosys / Synthesis Passes (7–13)
7. Real-RTL benchmark of `pack_popcount_lut6.so` on `lb_koios_red` and `bnn_xnor_2048mac.v` *(Done — #3)*
8. Generalize `pack_popcount_lut6.cc` to `pop4`/`pop5` and 3:2 compressor trees (to catch `s4` groups in `bnn_xnor_2048mac.v`)
9. Canonic-Signed-Digit (CSD) constant-multiplier synthesis pass for `qnn_conv2d_3x3` / `firfix`
10. Exact `LUT6_2` dual-output SAT packer for shared-input 5-input cones (cut LUT sites in control/ALU logic)
11. `SRL16E`/`SRL32E` shift-register inference pass for FIR delay lines and streaming activation windows
12. `RAMB18E1`/`RAMB36E1` weight-banking pass for dual-port `2×` read bandwidth in QNN layers
13. Automatic `MREG=1`/`PREG=1` pipelining pass for `DSP48E1` when latency budget allows (`+2×` `Fmax`)

### Formal Verification & E-Graphs (14–18)
14. Independent second-solver `Bitwuzla` cross-check of 8 Z3-synthesized `DSP48E1` layouts *(Done — #4)*
15. Differential `Bitwuzla` fuzzing of `xilinx_dsp_pack.so` output netlists against pre-pass RTLIL
16. Interval-arithmetic lattice inside `egglog` v2 for exact guard-bit tightening without hard-coded `T` limits
17. `egglog` extraction pass targeting mixed `DSP48E1` + `LUT6` Pareto frontier (not just minimum DSP)
18. `EQY` partition-level equivalence proof for `ebaz_gpio_qnn_4x` post-synth netlist vs golden Verilog

### `nextpnr-xilinx` & Placement/Timing (19–24)
19. Skip or damp HeAP `iter #1` spread blowup in `placer_heap.cc` (`39.55s` single iteration on `c12k_csa`)
20. Dedicated `DSP48E1` column `PCIN`/`PCOUT` cascade placement constraint generator
21. Populate missing `DSP48E1` `MREG=0` timing arcs in local `chipdb` patch to close the `360 vs 133 MHz` STA gap
22. `bit2fasm` diff tool to inspect `M_AXI_GP0` routing bits against known-good PS7 bitstream
23. Automated multi-seed `nextpnr` Pareto cache keyed by `(netlist_sha256, flags_hash)`
24. Incremental critical-path fanout cloning guided by post-route `nextpnr` slack report

### ML Workloads & PS/PL System (25–30)
25. `BRAM`-backed ping-pong streaming harness so PS7 feeds continuous digit batches without EMIO polling
26. Keyword-spotting (`KWS`) 1D-CNN quantized audio demo (`INT4`/`INT2`) targeting `ebaz`
27. Tiny 2-head quantized transformer attention PE (`Q·K^T` + piecewise-linear softmax) benchmark
28. `ebaz_gpio_bnn12k` dual-clock / pipelined output signature readback to push past `114.29 MHz`
29. Automated regression matrix runner comparing `openxc7-ml` throughput vs Ryzen AI 7 350 `ONNX Runtime` (`batch=1, 4, 16`)
30. Reproducible `pixi` + `Podman` one-command artifact bundle script for reproducing all Round 1 + Round 2 tables
