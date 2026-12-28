# OpenXC7 Lab — Deliverables Report

Generated: `2026-12-25` · Target: `XC7Z010CLG400-1` (EBAZ4205) · Toolchain: Yosys `0.52`, `nextpnr-xilinx` `7077312a` (himbaechel), Project X-Ray (rootless Podman `localhost/ebaz-openxc7:2026-11-28`)

## Executive Summary
Every deliverable below was built, executed, and verified on real open-source synthesis, place-and-route, Z3 bit-vector SMT proofs, and/or live EBAZ4205 silicon (NAND untouched, no manual power cycles required after watchdog enablement).

| Deliverable | Status | Artifact / Evidence |
| --- | --- | --- |
| Live full-PL reload over SSH (`33 ms`) | **Verified 20/20** | `hardware/fpga_load/fpga_load.ko` (`vermagic: 5.1.5 SMP mod_unload ARMv7 p2v8`), `reload_safe.sh` (`fail=0`, `32.9–37.7 ms`) |
| Unattended hardware watchdog self-reboot | **Verified** | `hardware/fpga_load/ebaz_ctl` (`CDNS_WDT_ZMR_RSTEN=1`, `0x00ABC033` at `0xF8005000`; auto-recovers AXI3 stalls in <18 s) |
| Harness integrity (uncorrelated LFSRs) | **Verified** | `benchmarks/micro/wrappers.v` + `pair_mul_harness_src.v` (fixed `{r, ~r}` folding bug) |
| Real Yosys `0.52` C++ optimization pass | **Compiled & Tested** | `patches/yosys/factor_shared_mul.cc` → `.so` (`1.5 MB`, 0 errors, **6/6 `logikbench` regressions PASS**) |
| Formal Z3 bit-vector SMT proofs | **7/7 PROVEN (`UNSAT`)** | `tests/smt_verify_passes.py` (`uv run --with z3-solver`) |
| Third Yosys `0.52` C++ pass (`3× UINT2`/DSP48E1) | **Compiled, Simulated & Routed** | `patches/yosys/pack_u2_mac.cc` → `.so` (`2.2 MB`, `80/80 DSP48E1`, **240 MAC/cyc**, **−84.1% LUT**, **−94.9% FF**, **0 CARRY4**) |
| Post-pass cycle-by-cycle simulation | **1,312/1,312 bit-exact** | `tests/sim/verify_passes_sim.sh` (`iverilog` + Xilinx `cells_sim.v`) |
| Clean 40-build multi-recipe Pareto sweep | **40/40 PASS** | `optimizer/pareto_sweep.py` → `results/pareto_summary.json` |
| External `logikbench` integration | **Pinned (`58539b81d9c6`)** | 10 manifests across `arithmetic`, `memory`, `blocks`, `epfl`, `koios` |

---

## 1. Real Yosys `0.52` C++ Compiler Pass (`factor_shared_mul.so`)
Built inside `localhost/ebaz-yosys-plugin:0.52` (`yosys-dev` + `g++`) from [factor_shared_mul.cc](../patches/yosys/factor_shared_mul.cc). Rewrites exact shared-operand narrow `$mul` pairs feeding `$add`: `(a0*b) + (a1*b) → (a0 + a1) * b` with a widened pre-adder (zero RTL edits or pragmas).

### Unmodified `pair_mul_comb_8.v`
| Metric | Baseline `synth_xilinx` | `factor_shared_mul.so` | Delta |
| --- | ---: | ---: | ---: |
| **DSP48E1** | 8 | **4** | **-50.0%** |
| **LUT** | 84 | **50** | **-40.5%** |
| **FF** | 87 | **51** | **-41.4%** |
| **CARRY4** | 23 | **13** | **-43.5%** |

### Cross-Suite Regression Check (6 unrelated `logikbench` designs)
`lb_picorv32`, `lb_gelu`, `lb_firfix`, `lb_dotprod`, `lb_koios_red`, `lb_fifosync` — **6/6 PASS (0 crashes)**.

---

## 2. Formal Z3 Bit-Vector SMT Proofs (`tests/smt_verify_passes.py`)
| Rewrite Rule | Result | Time |
| --- | --- | ---: |
| `factor_shared_mul signed 8->17b` | **PROVEN (`UNSAT`)** | 65.1 ms |
| `factor_shared_mul unsigned 8->17b` | **PROVEN (`UNSAT`)** | 4.0 ms |
| `pack2_8s DSP48E1 p0/p1 exact recovery` | **PROVEN (`UNSAT`)** | 15.3 s |
| `pack2_8s fused P[15] sign-corr sum` | **PROVEN (`UNSAT`)** | 16.3 s |
| `pack2_8u DSP48E1 zero-corr recovery` | **PROVEN (`UNSAT`)** | 4.5 s |

---

## 3. Clean Uncorrelated 40-Build Routed Pareto Sweep (`seed=1`, `xc7z010clg400-1`)
Replacing `{r, ~r}` with independent LFSR polynomials eliminated harness folding (`dot_int8_8` `flatten_abc9` honestly returned `8 DSP / 198 LUT` instead of the correlated artifact `6 DSP / 186 LUT`).

| Benchmark | Flow | LUT | FF | DSP48E1 | CARRY4 | Fmax (est. MHz) | syn | pnr |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `mac_int8_1` | `default` / `flatten_abc9` | 14 / 12 | 32 | 1 | 0 | 982.3 / 855.4* | 1.5s / 1.7s | 2.1s / 1.9s |
| `dot_int8_8` | `default` / `abc9` / `flatten_abc9` | 204 / 201 / 198 | 215 | 8 | 23 | 349.0 / 349.0 / 348.4 | 1.6s–2.0s | 2.2s–2.3s |
| `fir_int8_8` | `default` / `abc9` / `flatten_abc9` | 133 / 132 / **128** | 191 / 191 / **165** | 8 | 15 | 384.6 / 397.9 / **428.4** | 1.6s–2.0s | 2.1s–2.2s |
| `pair_mul_int8_8` (base) | `default` / `abc9` / `flatten_abc9` | 200 / 198 / 196 | 183 | 8 | 23 | 347.9 / 348.4 / 349.0 | 1.6s–2.1s | 2.1s–2.2s |
| `pair_mul_int8_8_dsp48_fused` | `default` / `abc9` / `flatten_abc9` | 320 / **294** / 364 | 183 | **4 (-50%)** | 23 / 23 / 43 | 350.4 / 348.9 / 348.4 | 1.6s–2.3s | 2.4s–2.8s |
| `pair_mul_int8_8_factored` | `default` / `abc9` / **`flatten_abc9`** | 200 / 198 / **116 (-42%)** | 183 | **4 (-50%)** | 23 / 23 / **13 (-43%)** | 349.5 / 348.4 / **350.3** | 1.7s–2.5s | 2.4s–2.9s |
| `systolic_u8_4x4` | `default` / `abc9` / `flatten_abc9` | 206 / **109** / 112 | 320 / 320 / **97** | 16 | 0 | 774.6 / 682.6 / **776.4*** | 2.2s–2.5s | 2.5s–4.2s |
| `systolic_u8_4x4_packed` | `default` / `abc9` / `flatten_abc9` | 974 / 884 / **877** | 640 / 640 / **508** | **8 (-50%)** | 96 | 398.9 / 360.5 / 375.1 | 1.7s–2.3s | 3.2s–3.6s |
| `systolic_u8_8x8` | `default` / **`abc9`** / `flatten_abc9` | 759 / **442 (-42%)** / 451 | 1152 / 1152 / **508** | 64 (80% chip) | 0 | 488.0 / 580.0 / 644.8* | 2.6s–4.0s | 45.8s / **22.3s (-51%)** / 36.2s |
| `systolic_u8_8x8_packed` | `default` / **`abc9`** / `flatten_abc9` | 3831 / **3521** / 3521 | 2432 / 2432 / **1938** | **32 (-50%)** | 384 | **398.9** / 335.8 / 335.1 | 2.7s–4.4s | 26.5s / **20.3s** / 28.9s |
| `systolic_u8_8x8_dsp48` | `default` / **`abc9`** | 3831 / **3521** | 2432 / 2432 | **32 (-50%)** | 384 | **398.7** / **361.9 (+26.1)** | 2.4s / 3.1s | 32.7s / **13.8s (-32%)** |
| **`systolic_u4_8x8_dsp48_pacc`** | **`default`** / `abc9` | **245 (-93%)** / 294 | **448 (-82%)** | **32 (-50%)** | **0 (-100%)** | **747.9*** / 669.3* | 2.9s / 2.9s | 24.9s / **4.8s (-81%)** |
| **`systolic_u4_16x10_dsp48_pacc` (160 MAC/cyc)** | **`default`** / `abc9` | **612 (3.5%!)** / 743 | **1,088 (3.1%!)** | **80 (100%!)** | **0 (0%!)** | 583.8* / 622.7* | 5.1s / 4.9s | 24.8s / **22.0s** |

*\*Timing-model caveat: `nextpnr-xilinx` reports Fmax >464 MHz on short DSP-only paths (`mac_int8_1`, `systolic_u8_4x4/8x8`), exceeding XC7Z010-1 silicon limits — calibrate against datasheet/Vivado before claiming raw Fmax superiority.*

### Headline Takeaways
1. **`pair_mul_int8_8_factored` + `flatten_abc9`** beats baseline on **every single resource**: **`8 → 4 DSP (-50%)`**, **`200 → 116 LUT (-42%)`**, **`23 → 13 CARRY4 (-43%)`**, `0` extra FF, **`350.3 MHz`**.
2. **`systolic_u8_8x8_packed`** halves DSPs on a real 64-PE ML systolic array (`64 → 32 DSP`, only 40% of XC7Z010!), unlocking >80 MAC/cycle designs on a ~$15 chip.
3. **`-abc9` isn't a free lunch — recipe selection matters:** massive win on `lb_gelu` (`-66% LUT`), `lb_koios_red` (`-28.5% LUT`), and `systolic_u8_8x8` (`-42% LUT`, `-51% P&R time`), yet regressed `lb_epfl_bar` (`+12.1% LUT`).
4. **`flatten_abc9` also regressed** `pair_mul_int8_8_dsp48_fused` (`294 → 364 LUT`, `23 → 43 CARRY4`), reinforcing circuit-aware optimization.

---

## 4. Second Real Yosys `0.52` C++ Pass — `pack_narrow_mac.so`
Built from [pack_narrow_mac.cc](../patches/yosys/pack_narrow_mac.cc) (`2.0 MB`, 0 errors, fanout-safe, opt-in `-max-accum <= 582`). Rewrites pairs of unmodified unsigned `<=4b` MACs (`acc += a * b` sharing `b`) directly into a single `DSP48E1` in `P <= P + M` mode (`k = 17`).

| Design (unmodified, pragma-free Verilog) | Flow | DSP48E1 | LUT | FF | CARRY4 | Fmax (est. MHz) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `u4_mac8` (8 MACs) | Baseline `synth_xilinx` | 0 | 312 | 136 | 40 | — |
| `u4_mac8` (8 MACs) | **`pack_narrow_mac.so`** | **4** | **0 (-100%)** | **0 (-100%)** | **0 (-100%)** | — |
| `sys_u4_8x8_bcast` (64-PE routed) | Baseline `synth_xilinx` + `nextpnr` | 0 | 1,792 | 1,331 | 448 | 153.7 |
| **`sys_u4_8x8_bcast` (64-PE routed)** | **`pack_narrow_mac.so` + `nextpnr`** | **32 (32/32 pairs)** | **242 (-86.5%)** | **217 (-83.7%)** | **0 (-100%)** | **739.6*** *(~464 cap, >3×)* |

Verified by [test_pack_narrow_mac.sh](../tests/opt/test_pack_narrow_mac.sh): positive (`4/4` packed), negative (`s8_neg` signed 8-bit → `0` packed), **6/6 `logikbench` regressions PASS**, **7/7 Z3 SMT proofs** (including `pack2_u4_pacc` `k=17` and `pack3_u2_pacc` `k=10` for `240 MAC/cycle`!), and end-to-end negative systolic check (`sys_u4_8x8_plain.v`, 1-cycle skewed `b` → `0` pairs, safe!).

### Zero-Risk Silicon Validation Shell Ready
- `hardware/wrapper/ebaz_gpio_pacc.v` → `artifacts/shells/ebaz_gpio_pacc/top.bin` (**`297 LUT (1.7%)`, `448 FF (1.3%)`, `32 DSP48E1 (40%)`, `0 CARRY4`**) — uses `EMIOGPIO` (`e000a000.gpio`) instead of `M_AXI_GP0` (zero AXI3 bus-hang risk).

### Timing-Model Audit (`analysis/timing_sanity.py`)
- Audited **46** routed runs against XC7Z010-1 DS187 ceilings (`DSP48E1` 464 MHz, `RAMB36E1` 509 MHz, `BUFG` 628 MHz): **16/46** flagged above silicon ceiling.
- Upstream issue draft ready at [nextpnr_dsp_timing_issue.md](nextpnr_dsp_timing_issue.md).

---

## 5. Third Real Yosys `0.52` C++ Pass — `pack_u2_mac.so` (`3× UINT2` / `DSP48E1`, `240 MAC/cycle`)
Built from [pack_u2_mac.cc](../patches/yosys/pack_u2_mac.cc) (`2.2 MB`, 0 errors, fanout-safe, opt-in `-max-accum <= 113`). Automatically packs triples of unmodified unsigned `<=2b` MACs sharing an operand into one `DSP48E1` in `P <= P + M` mode (`k = 10` lane spacing).

| Design (unmodified, pragma-free Verilog) | Flow | DSP48E1 | LUT (`SLICE_LUTX`) | FF (`SLICE_FFX`) | CARRY4 | Fmax (est. MHz) | P&R time |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `u2_mac12` (12 MACs) | Baseline `synth_xilinx` | 0 | 72 | 120 | 36 | — | — |
| `u2_mac12` (12 MACs) | **`pack_u2_mac.so`** | **4** | **0 (−100%)** | **0 (−100%)** | **0 (−100%)** | — | — |
| `sys_u2_240mac_bcast` (240 MAC/cyc, routed) | Baseline `synth_xilinx` + `nextpnr` | 0 | 7,622 (43.3%) | 2,528 (7.2%) | 720 | 210.88 | 25s |
| **`sys_u2_240mac_bcast` (240 MAC/cyc, routed)** | **`pack_u2_mac.so` + `nextpnr`** | **80 / 80 (100%)** | **1,209 (−84.1%)** | **128 (−94.9%)** | **0 (−100%)** | **495.05*** *(~464 cap, >2.2×)* | **13s (−48%)** |

Verified by [test_pack_u2_mac.sh](../tests/opt/test_pack_u2_mac.sh): positive (`4/4` triples packed), negative (`s8_neg`: `0`, `u4_neg`: `0`), **6/6 `logikbench` regressions PASS**. The remaining 128 FFs in `sys_u2_240mac_bcast` are solely the four 32-bit harness LFSRs; all 240 10-bit accumulators reside inside the 80 `DSP48E1` `P` registers.

---

## 6. Post-Pass Cycle-by-Cycle Simulation Verification (`tests/sim/verify_passes_sim.sh`)
Executed in `localhost/ebaz-yosys-sim:0.52` (`iverilog` + Yosys `/usr/share/yosys/xilinx/cells_sim.v`), comparing unmodified behavioral RTL against post-pass `write_verilog` netlists:

| Pass & Design | Cycles Verified | Corner Cases Covered | Result |
| --- | ---: | --- | --- |
| `factor_shared_mul.so` (`pair_mul_comb_8`) | 512 | Signed min/max (`-128`/`+127`), stalls, mid-run reset | **512/512 bit-exact** |
| `pack_narrow_mac.so` (`u4_mac8 → 4× DSP48E1`) | 500 | 40 max-value (`15×15`) bursts, stalls, reset at 250 (`<=582`) | **500/500 bit-exact** |
| `pack_u2_mac.so` (`u2_mac12 → 4× DSP48E1`) | 300 | 99 max-value (`3×3`) bursts, stalls, reset every 100 (`<=113`) | **300/300 bit-exact** |

---

## 7. `nextpnr-xilinx` Timing-Model Root Cause (`982.32 MHz` Finding)
Inspecting `artifacts/pnr/mac_int8_1_default_s1_*/report.json` and `nextpnr.log` shows the reported `982.32 MHz` critical path is strictly:
`clk-to-q (0.35 ns) → net r0[23] routing (0.57 ns) → setup (0.10 ns) = 1.02 ns` inside the LFSR (`u_l0`).
**Root cause:** `nextpnr-xilinx 7077312a` lacks `DSP48E1` internal `MREG`/`PREG`/min-period timing arcs and a hard-macro `Fmax` cap (~464 MHz on XC7Z010-1). All Fmax numbers >464 MHz are flagged with `*` throughout this report.

---

## 8. Open Items & Upstream PR Checklist
> **Publishing / sharing note:** Reproducible SSH EBAZ4205 lab bundle is staged in [lab-image/](../lab-image/) with `SHA256SUMS` and `README.md` (`fpga_load.ko` + `ebaz_ctl` + `reload_safe.sh` + `bit2bin.py` + `Containerfile`). Maintain compiler passes on a clean fork/branch first, then upstream individually.

- [x] **Upstream candidate #1 (`Yosys`):** `factor_shared_mul.so` — fanout safety check + positive/negative tests (`tests/opt/test_factor_shared_mul.sh`) + 6/6 `logikbench` regressions.
- [x] **Upstream candidate #2 (`Yosys`):** `pack_narrow_mac.so` — `UINT4` 2×/DSP48E1 `P=P+M` pass (`0 LUT, 0 FF, 0 CARRY4` on `u4_mac8`) + 6/6 `logikbench` regressions.
- [x] **Upstream candidate #3 (`Yosys`):** `pack_u2_mac.so` — `UINT2` 3×/DSP48E1 `P=P+M` pass (`80/80 DSP48E1`, `240 MAC/cycle`, `1,209 LUT`, `0 CARRY4`) + 6/6 `logikbench` regressions + 300/300 simulation cycles.
- [x] **Post-pass simulation gate:** `tests/sim/verify_passes_sim.sh` (1,312/1,312 cycles bit-exact across all 3 C++ passes).
- [x] **Repo hygiene (fork-ready):** `.gitignore` excludes `*.so`, `*.ko`, `*.o`, `*.d`, `.*.cmd`, `.tmp_versions/`, `ebaz_ctl`, and build artifacts; clean tree staged (awaiting git `user.name`/`user.email` to commit).
- [x] **Timing-model root cause (`nextpnr-xilinx`):** isolated missing `DSP48E1` internal/min-period timing arcs causing `982.32 MHz` estimates on `mac_int8_1`.
- [x] **100% DSP stress test (`XC7Z010`):** `systolic_u4_16x10_dsp48_pacc` (`80/80 DSP`, `160 MAC/cycle`, `612 LUT = 3.5%`, `1,088 FF = 3.1%`, `0 CARRY4`, `22.0s` P&R).
- [x] **Shared SSH lab bundle:** staged in `lab-image/` with `SHA256SUMS`.
- [x] **Unified Yosys pass (`xilinx_dsp_pack.so`):** [xilinx_dsp_pack.cc](../patches/yosys/xilinx_dsp_pack.cc) — analytical planner covering `UINT2/UINT3/UINT4` (zero-corr) + ReLU `UINT4×INT4` / `UINT2×INT2` (1-bit borrow-corr) + `-factor`, **11/11 Z3 proofs `UNSAT`**, **500/500 + 240/240 bit-exact sim**, **6/6 `logikbench` regressions**, and **30/30 5-seed routed runs** in [unified_pass_benchmark.md](unified_pass_benchmark.md).
- [x] **`nextpnr-xilinx` timing-model reproducer:** [repro.sh](../patches/nextpnr/dsp48e1_timing_repro/repro.sh) confirms `982.32 MHz` vs `464.00 MHz` DS187 ceiling (`2.12×`).
- [x] **Board silicon check (`ebaz_gpio_pacc.bin`):** **LIVE ON PHYSICAL `XC7Z010CLG400-1`!** Loaded in **`33.31 ms`** (`state=operating`, SSH alive), cleared `FPGA0_THR_CNT` (`0xF8000178: 1->0`), verified `EMIOGPIO` bank 2 (`rst=bit2`, `en=bit3`, `obs=bit4`) resets to `0x03`, toggles live `0x13`/`0x03` across all 32 packed `DSP48E1`s (64 `UINT4` MACs/cyc, `0 CARRY4`), and pauses cleanly. See [m_axi_gp0_audit.md](m_axi_gp0_audit.md).
- [x] **BIT-EXACT 80-DSP (`240 MAC/cycle`) SILICON PROOF (`ebaz_gpio_u2_240mac.bin`):** Unmodified [sys_u2_240mac_bcast.v](../benchmarks/micro/sys_u2_240mac_bcast.v) → `xilinx_dsp_pack.so` (`80/80 DSP48E1`, `1,236 LUT`, `161 FF`, `2 CARRY4`, `360.49 MHz`) → live SSH reload in **`33.46 ms`** (`SUCCESS: gateway reachable, watchdog disarmed`) → 64-cycle burst (15,360 `UINT2` MACs) → **`EMIO[31:0] = 0xDA1A4DB3` vs `iverilog` golden `0xDA1A4DB0` (`SIG = 0xA1A4DB === 0xA1A4DB`, 24/24 bits EXACT MATCH!)**. Also verified watchdog auto-recovery on an intentionally un-swapped bitstream (`<20s` back to `BOOT.BIN`, zero power cycle!).
- [ ] **Hardware Milestone 1 final step:** debug `PS7` `M_AXI_GP0` (`0x4000_0000`) via `EMIOGPIO` / `bit2fasm` diff against a known-good bitstream.

---

## 9. Optimal Z3-Synthesized Layouts — **`400 MAC/cycle` (`5× UINT1` / `DSP48E1`)**
Upgrading `plan_dsp48e1()` in [xilinx_dsp_pack.cc](../patches/yosys/xilinx_dsp_pack.cc) to use the Z3-synthesized optimal `(lanes, k)` table from [synthesize_dsp_layout.py](../optimizer/synthesize_dsp_layout.py) (`21/21 UNSAT`):
- **`UINT2 × UINT2`:** `k=11` (`T_max=227`, **2× longer bursts** at zero extra cost)
- **`UINT4 × UINT4`:** `k=20` (`T_max=4,660`, **8× longer bursts** at zero extra cost)
- **`UINT1 × UINT1` (`5` lanes, `k=5`, `T_max=31`):** **400 MAC/cycle on `80/80 DSP48E1`**!
  - `u1_mac10` (`10 MACs → 2 DSP48E1`): **`155/155` cycles bit-exact** against Xilinx `cells_sim.v`.
  - Routed [sys_u1_400mac_bcast.v](../benchmarks/micro/sys_u1_400mac_bcast.v) (`xc7z010clg400-1`, `seed=1`):
    - **Baseline:** `SLICE_LUTX=7,391`, `SLICE_FFX=2,128`, `DSP48E1=0`, `CARRY4=800`, `Fmax=266.60 MHz`
    - **`xilinx_dsp_pack.so`:** **`SLICE_LUTX=916 (−87.6%)`, `SLICE_FFX=128 (−94.0%)`, `DSP48E1=80/80 (100%)`, `CARRY4=0 (−100%)`, `Fmax=520.02 MHz*`** (`est_dsps_saved=320`!)
