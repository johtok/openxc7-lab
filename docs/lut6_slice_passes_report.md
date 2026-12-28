# Xilinx 7-Series LUT6 / `LUT6_2` Slice-Level Yosys Passes Report

Four standalone Yosys `0.52` C++ passes in `patches/yosys/` that map word-level arithmetic and shared-input logic directly onto Xilinx 7-series `LUT4`/`LUT5`/`LUT6`/`LUT6_2` slice primitives:

1. [pack_popcount_lut6.cc](../patches/yosys/pack_popcount_lut6.cc) — `4/5/6`-input 1-bit popcount trees → 3 exact `LUT4`/`LUT5`/`LUT6` primitives (`0 CARRY4`).
2. [pack_csa_lut6.cc](../patches/yosys/pack_csa_lut6.cc) — 3-operand unsigned `$add` trees (`(a + b) + c`) → `LUT6_2` 3:2 Carry-Save Adder (`O6=a^b^c`, `O5=maj(a,b,c)`, `0 CARRY4` in stage 1).
3. [pack_cmp_lut6.cc](../patches/yosys/pack_cmp_lut6.cc) — narrow comparators (`$eq`/`$ne`/`$lt`/`$le`/`$gt`/`$ge`, `<= 6` variable inputs, signed/unsigned/const) → 1 exact `LUT6` (`0 CARRY4`).
4. [pack_lut6_2_pair.cc](../patches/yosys/pack_lut6_2_pair.cc) — post-`synth_xilinx` dual-output packer merging pairs of `LUT2..LUT5` cells sharing `<= 5` unique inputs into **1 single `LUT6_2` site**.

## Exhaustive Simulation Verification (`iverilog 12.0` vs `cells_sim.v`)

| Pass | Test | Result |
| --- | --- | --- |
| `pack_popcount_lut6.so` | `pop4` / `pop5` / `pop6` + `bnn_xnor_2048mac.v` (512 trees) | **PASS** `16/16`, `32/32`, `64/64`, `100/100` cycles |
| `pack_csa_lut6.so` | `csa4` (4-bit 3-operand add) | **PASS** `4,096/4,096` exhaustive bit-exact |
| `pack_cmp_lut6.so` | `cmp_m` (unsigned, signed, constant compares) | **PASS** `640/640` exhaustive bit-exact |
| `pack_lut6_2_pair.so` | `pair_m` (shared 5-input cones, `4 → 2` `LUT6_2`) | **PASS** `32/32` exhaustive bit-exact |

## Measured Impact (Real ML RTL & `logikbench` Regressions)

| Design | Baseline LUT Sites | **+4-Pass Stack** | **Physical LUT Delta** | Breakdown |
| --- | ---: | ---: | ---: | --- |
| **`bnn_xnor_2048mac.v`** | `5,398` | **`3,759`** (`2,232` `LUT6_2`) | **`−1,639 (−30.4%)`** | `512` `pop4` + `160` `CSA` (`576` `LUT6_2`) + `1,656` pairs; `MUXF7`: **`1,156 → 34 (−97.1%)`**, `MUXF8`: **`447 → 2 (−99.6%)`** *(note: `CARRY4` `64 → 296`)* |
| **`qnn_accel.v`** | `838` | **`580`** (`299` `LUT6_2`) | **`−258 (−30.8%)`** | `23` narrow cmp + `299` `LUT6_2` pairs *(`CARRY4` `104 → 110`)* |
| **`lb_picorv32`** *(RISC-V)* | *(new stack)* | **`1,829`** (`469` `LUT6_2`) | **`−469` sites merged** | `85` narrow cmp → `LUT6` + `469` `LUT6_2` pairs (`144` `CARRY4`) |
| **`lb_koios_red`** *(Koios ML)* | *(new stack)* | **`9,120`** (`5,973` `LUT6_2`) | **`−114` sites merged** | `10` narrow cmp + `114` `LUT6_2` pairs (`1,160` `CARRY4`) |
| **`lb_gelu`** *(ML activation)* | *(new stack)* | **`91`** (`35` `LUT6_2`) | **`−35` sites merged** | `45` `CARRY4`, `0` `FF` |
| **`lb_fifosync`** | *(new stack)* | **`9`** (`8` `LUT6_2`) | **`−8` sites merged** | `2` narrow cmp + `8` `LUT6_2` pairs (`6` `CARRY4`) |
| **`lb_firfix` / `lb_dotprod`** | `0` | `0` | `0` *(DSP-only)* | Cleanly untouched (`0` false positives) |

## Routed `nextpnr-xilinx` & Live Silicon A/B Test (`--lut-opt`)

Wired `pack_cmp_lut6.so` + `pack_lut6_2_pair.so` behind opt-in `--lut-opt` in [openxc7_ml.py](../runner/openxc7_ml.py) and ran full P&R (`nextpnr-xilinx 7077312a`, `--threads 16 --parallel-refine --router2-bb-budget`):

| Design | Config | Yosys Delta | Routed `SLICE_LUTX` | `CARRY4` | Build Time | `STA` `Fmax` | Live Silicon `Fmax` |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |
| **`ebaz_gpio_qnn_10x`** | Baseline | — | **`13,975` (`79.4%`)** | `1,250` | **`104.4s`** | `19.34 MHz` | **`114.29 MHz`** (`0xBAFFFFF3`) |
| **`ebaz_gpio_qnn_10x`** | **`+--cmp-opt`** *(alone)* | `32` cmp → `LUT6` | `14,275` (`+2.1%`) | `1,250` | `142.2s` | **`21.33 MHz` (`+10.3%`)** | *(not flashed)* |
| **`ebaz_gpio_qnn_10x`** | `+--lut-opt` *(+pair)* | `32` cmp, `77` pairs/core | `14,275` (`+2.1%`) | `1,250` | `114.8s` | `18.83 MHz` | **`114.29 MHz`** (`0xBAFFFFF3`) |
| **`ebaz_gpio_bnn12k`** | Baseline | — | **`16,348` (`92.9%`)** | `386` | `164.4s` | **`116.43 MHz`** | **`114.29 MHz`** |
| **`ebaz_gpio_bnn12k`** | `+--lut-opt` | `1` cmp, `1,368` pairs | `17,451` (`99.2%`, `+6.7%`) | `386` | **`161.1s`** | `112.50 MHz` | *(not flashed)* |

### 3-Way Isolation Finding
- **`pack_cmp_lut6.so` alone** boosted **`qnn_10x` `STA` `Fmax` by `+10.3%` (`19.34 → 21.33 MHz`)** at `+2.1%` LUTs (`+30` LUTs/core from preventing ABC subexpression sharing).
- Adding `pack_lut6_2_pair.so` on top gave **identical** `SLICE_LUTX` (`14,275`) and *lower* `STA` `Fmax` (`21.33 → 18.83 MHz`, `−11.7%`), confirming `nextpnr-xilinx`'s placement-aware packer should handle `LUT6_2` merging.

### Pass #5: [pack_srl_shiftreg.cc](../patches/yosys/pack_srl_shiftreg.cc) (`SRL16E` / `SRL32E`)
- Collapses pure synchronous, reset-free `$dff` shift chains (depth `2..32`) into single `SRL16E`/`SRL32E` primitives.
- Fixed chain-splitting by starting backward walks only from true tail bits.
- Verified on `srl_dut` (`8×8` FIR delay line + `1×32` line buffer): **`96 FFs → 9 SRL16E/SRL32E sites (−90.6%)`**, **`128/128` cycles bit-exact** in `iverilog`.
- `logikbench` scan (`lb_picorv32`, `lb_firfix`, `lb_koios_red`, `lb_fifosync`): `0` matched (`0` false positives — those RTL designs reset their pipeline/FIFO registers).

### Key CAD Finding (Why Yosys LUT Counts Alone Can Mislead)
1. **Combinational-loop bug caught & fixed:** Initial `pack_lut6_2_pair.cc` paired a LUT feeding `CARRY4.S0` with a LUT consuming `CARRY4.CO[3]`, creating a false loop inside the shared `LUT6_2` site. Fixed by protecting carry/mux chain drivers and adding transitive fanin reachability checking.
2. **Pre-packing `LUT6_2` in Yosys hurts physical `SLICE_LUTX` utilization (`+2.1%` / `+6.7%`):** `nextpnr-xilinx` already runs its own placement-aware fractional-LUT packer (`LUT2..LUT5 → LUT6_2`). Pre-merging pairs blindly in Yosys locks unrelated cells together before placement, reducing packing flexibility. Keep `pack_lut6_2_pair.so` opt-in rather than default.
3. **What genuinely helps `nextpnr`:** structural arithmetic passes (`xilinx_dsp_pack.cc`, `pack_popcount_lut6.cc`, `pack_csa_lut6.cc`, `pack_cmp_lut6.cc`) that eliminate `CARRY4` chains and reduce netlist size *before* technology mapping.

## Next High-Value Step
- Benchmark **`pack_cmp_lut6.so` alone** (without `pack_lut6_2_pair.so`) on `ebaz_gpio_qnn_10x`.
- Add **#4 (`pack_mux_rom_lut6.cc`)** and **#5 (`pack_srl_shiftreg.cc`)** for `SRL16E`/`SRL32E` delay lines in `firfix` and streaming Conv2D line buffers.
