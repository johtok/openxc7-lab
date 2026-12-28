# Round 3 Execution Report — 100% DSP Silicon Milestones, `pop4/pop5/pop6` & `DSP48E1` STA Audit

All 5 approved targets completed and verified on real tools and live `EBAZ4205` (`XC7Z010CLG400-1`) silicon (`IO_PLL = 1600.0 MHz`, `SLCR` explicitly unlocked with `0xDF0D` and every `FPGA0_CLK_CTRL` divider read back and asserted; stock `50.00 MHz` restored after every sweep).

## Summary of Verified Results

| # | Deliverable | Build / Sim | Live Silicon Result |
| --- | --- | --- | --- |
| **#1** | [ebaz_gpio_u1_400mac.v](../hardware/wrapper/ebaz_gpio_u1_400mac.v) (`80/80 DSP48E1`, `400 MAC/cyc`, zero-corr `5× k=5`) | `81.5s`, `953 LUT (5.4%)`, `160 FF`, `2 C4`, `est_dsps_saved=320`, `STA=447.83 MHz*` | **`0xEF258083 === 0xEF258080` exact**, **PASS `160.00 MHz` → `64.00 GMAC/s` (`128.00 GOP/s`)**; cliff `200.00 MHz` (`0xE1595C63`) |
| **#2** | [ebaz_gpio_qnn_10x.v](../hardware/wrapper/ebaz_gpio_qnn_10x.v) (`10×` parallel `qnn_digits.onnx`, `80/80 DSP48E1`, digits `0..9`) | `104.4s`, `13,975 LUT (79.4%)`, `860 FF`, `1,250 C4`, `STA=19.34 MHz` | **`0xBAFFFFF3 === 0xBAFFFFF0` exact (`10/10` cores)**, **PASS `114.29 MHz` → `14.11M inf/s` (`132.1×` vs Ryzen AI 7 350 single-thread `ONNX Runtime`)**; cliff `133.33 MHz` (`9/10`, `0xBAFFEFF3`) |
| **#3** | [pack_popcount_lut6.cc](../patches/yosys/pack_popcount_lut6.cc) generalized to `pop4/pop5/pop6` (`LUT4`/`LUT5`/`LUT6`, `0 CARRY4`) | `pop4`: **`16/16`**, `pop5`: **`32/32`**, `pop6`: **`64/64`** exhaustive bit-exact; `bnn_xnor_2048mac.v`: **512/512 `s4` trees packed**, **`100/100` cycles bit-exact** | **`4,656 → 3,147` est. LCs (`−32.4%`)**, `MUXF7` `1,156 → 32 (−97.2%)`, `MUXF8` `447 → 2 (−99.6%)`, `LUT6` `3,688 → 677 (−81.6%)`, `abc` `3s → 0s` *(downstream `CARRY4` rose `64 → 320`)* |
| **#4** | [dsp48e1_sta_audit.py](../analysis/dsp48e1_sta_audit.py) | Confirmed from `report.json` that **`contains_dsp=False`** on every `MREG=0, PREG=1` shell in `nextpnr-xilinx 7077312a` | Explains both optimistic `360.49/447.83 vs 133.33/160.00 MHz` (`u2_240mac`/`u1_400mac`) and false-path `23.40/19.34 vs 160.00/114.29 MHz` (`qnn_4x`/`qnn_10x`) |
| **#5** | `nextpnr-xilinx` `HeAP` `iter #1` spread blowup | Root cause documented in [heap_legalisation_analysis.md](heap_legalisation_analysis.md): `iter #1` is `39.55s` (`33.6%` of HeAP) due to `675×` wirelen blowup; reducing `CARRY4` congestion in synthesis cut strict legalisation `7.47×` (`218.89s → 29.30s`) | Pure-fabric `ebaz_gpio_bnn12k` STA `116.43 MHz` matched silicon `114.29 MHz` within **`1.8%`** |

## Full `SLCR`-Verified Live Silicon Shmoo Tables

### `ebaz_gpio_u1_400mac` (`80/80 DSP48E1`, `400 MAC/cycle`, `953 LUT`)
| `DIV=(d0,d1)` | `FCLK0` (MHz) | `rb` | Observed | Result | Throughput |
| --- | ---: | --- | --- | --- | ---: |
| `(16,4)..(4,4)` | `25.00 – 100.00` | exact | `0xEF258083` | **PASS** | `10.0 – 40.0 GMAC/s` |
| `(7,2)` | `114.29` | `0x00200700` | `0xEF258083` | **PASS** | `45.7 GMAC/s` (`91.4 GOP/s`) |
| `(6,2)` | `133.33` | `0x00200600` | `0xEF258083` | **PASS** | `53.3 GMAC/s` (`106.7 GOP/s`) |
| **`(5,2)`** | **`160.00`** | **`0x00200500`** | **`0xEF258083`** | **PASS** | **`64.0 GMAC/s` (`128.0 GOP/s`)** |
| `(4,2)` | `200.00` | `0x00200400` | `0xE1595C63` | FAIL | timing cliff |
| `(3,2)` | `266.67` | `0x00200300` | `0xED489DF3` | FAIL | timing cliff |

### `ebaz_gpio_qnn_10x` (`10×` parallel `qnn_digits.onnx`, `80/80 DSP48E1`, `13,975 LUT`)
| `DIV=(d0,d1)` | `FCLK0` (MHz) | `rb` | Observed | Result | Throughput |
| --- | ---: | --- | --- | --- | ---: |
| `(16,4)..(4,4)` | `25.00 – 100.00` | exact | `0xBAFFFFF3` | **PASS (`10/10`)** | `3.09 – 12.35M inf/s` |
| **`(7,2)`** | **`114.29`** | **`0x00200700`** | **`0xBAFFFFF3`** | **PASS (`10/10`)** | **`14.11M inf/s` (`132.1×` vs ORT)** |
| `(6,2)` | `133.33` | `0x00200600` | `0xBAFFEFF3` | FAIL (`9/10`) | core 8 trips first |
| `(5,2)` | `160.00` | `0x00200500` | `0xBAFFEFF3` | FAIL (`9/10`) | timing cliff |
| `(4,2)` | `200.00` | `0x00200400` | `0xBAFFE003` | FAIL (`0/10`) | timing cliff |
| `(3,2)` | `266.67` | `0x00200300` | `0xBAFFC003` | FAIL (`0/10`) | timing cliff |

## Bug Caught & Fixed During Verification
- Writing `0xF8000170` (`FPGA0_CLK_CTRL`) without first unlocking `SLCR` (`0xF8000008 = 0xDF0D`) silently leaves the divider at `0x00400800` (`50.00 MHz`). All shmoo numbers above were re-run with explicit `SLCR` unlock and per-step register readback assertion (`assert rb == ctrl`).
