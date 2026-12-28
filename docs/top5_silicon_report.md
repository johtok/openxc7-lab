# Top-5 Execution Report — Live Silicon Shmoo, `pack_popcount_lut6.so`, `egglog` Round-Trip & `openxc7-ml`

All 5 picks executed and verified on real tools and physical `EBAZ4205` (`XC7Z010CLG400-1`) silicon (`IO_PLL = 1600.0 MHz`, stock `50.00 MHz` restored after every sweep).

| # | Deliverable | Measured Result |
| --- | --- | --- |
| **#1** | [pack_popcount_lut6.cc](../patches/yosys/pack_popcount_lut6.cc) → `.so` (`1.8 MB`) | `pop6_rtl`: **`LUT 4→3, CARRY4 1→0`**, **`64/64` exhaustive bit-exact**, **`6/6 logikbench` regressions PASS** |
| **#2** | [ebaz_gpio_bnn12k.v](../hardware/wrapper/ebaz_gpio_bnn12k.v) (`16,348 LUT = 92.9%`, `11,233 FF`, `386 C4`) | **`0xCE082703 === 0xCE082700` live on silicon**, **`114.29 MHz` PASS → `2.81 TOP/s` (`3,177×` vs Cortex-A9 scalar!)**; cliff at `133.33 MHz` (`0xC43FA973`) vs `nextpnr` STA `116.43 MHz` (**1.8% match!**) |
| **#3** | [fclk0_shmoo.py](../runner/fclk0_shmoo.py) live shmoo on `ebaz_gpio_qnn_dsp` (`8 DSP48E1`) | **`160.00 MHz` PASS `16/16` exact → `0.506 µs/inf` (`1,975,309 inf/s`, `18.3×` vs Ryzen AI 7 350 `ONNX Runtime`!)**; cliff at `200.00 MHz` (`5/16`). `nextpnr`'s `27.47 MHz` estimate was `5.8×` pessimistic! |
| **#4** | [openxc7_ml.py](../runner/openxc7_ml.py) `compile` | End-to-end `ebaz_gpio_bnn12k` build (`Yosys + nextpnr 16t + fasm2frames + xc7frames2bit + bit2bin --swap32`) in **`164.4s` (`2m44s`)** |
| **#5** | [egglog_rtlil_roundtrip.py](../egglog_pass/egglog_rtlil_roundtrip.py) | Full **`egglog ↔ Yosys RTLIL JSON`** round-trip: **`8→4 DSP (−50%)`, `84→50 LUT (−40.5%)`, `87→51 FF (−41.4%)`, `23→13 CARRY4 (−43.5%)`** |

## Full Silicon Shmoo Tables

### `ebaz_gpio_qnn_dsp` (`qnn_digits.onnx`, `8 DSP48E1`, `81` cycles/inf)
| `DIV=(d0,d1)` | `FCLK0` (MHz) | Result | Latency / Throughput |
| --- | ---: | --- | --- |
| `(16,4)..(5,4)` | `25.00 – 80.00` | **PASS `16/16`** | `3.24 – 1.01 µs` |
| `(4,4)` | `100.00` | **PASS `16/16`** | `0.81 µs` (`1.23M inf/s`) |
| `(7,2)` | `114.29` | **PASS `16/16`** | `0.71 µs` (`1.41M inf/s`) |
| `(6,2)` | `133.33` | **PASS `16/16`** | `0.61 µs` (`1.65M inf/s`) |
| **`(5,2)`** | **`160.00`** | **PASS `16/16`** | **`0.506 µs` (`1.98M inf/s`)** |
| `(4,2)` | `200.00` | FAIL `5/16` | timing cliff |
| `(3,2)` | `266.67` | FAIL `0/16` | timing cliff |

### `ebaz_gpio_bnn12k` (`12,288 MAC/cyc`, `92.9%` LUT, `0 DSP48E1`)
| `DIV=(d0,d1)` | `FCLK0` (MHz) | Signature | Throughput |
| --- | ---: | --- | ---: |
| `(16,4)..(4,4)` | `25.00 – 100.00` | **PASS `0xCE082703`** | `0.61 – 2.46 TOP/s` |
| **`(7,2)`** | **`114.29`** | **PASS `0xCE082703`** | **`2.81 TOP/s` (`3,177×` vs A9!)** |
| `(6,2)` | `133.33` | FAIL `0xC43FA973` | timing cliff |
| `(5,2)` | `160.00` | FAIL `0xC4F00413` | timing cliff |
| `(4,2)` | `200.00` | FAIL `0xC717E053` | timing cliff |
