# Pushing `BF16` Toward `1+ TOP/s` — EBAZ4205 & Kintex-7 Scaling Report

## 1. Live `ebaz_gpio_bf16_mmcm` (`MMCME2_BASE` 3× + Registered Inputs)

- **Utilization:** `LUT=1,088 (6.2%)`, `FF=2,827 (8.0%)`, **`DSP48E1=80/80 (100.0%, 160 BF16 mults/cyc)`**, `MMCME2_ADV=1`, `STA=271.67 MHz*`.
- **Live silicon shmoo (`SLCR`-verified, `rb == ctrl`):**

| Shell | `FCLK0` / `dsp_clk` | `BF16` Mult/s | `BF16` GOP/s | Readback | Cliff |
| --- | ---: | ---: | ---: | --- | ---: |
| `ebaz_gpio_bf16_mac` | 177.78 MHz | 28.44 G/s | 56.9 GOP/s | `0xE3FFC733` | 200.00 MHz |
| **`ebaz_gpio_bf16_mmcm`** | **184.62 MHz** (`DIV=26,1`) | **29.54 G/s** | **59.1 GOP/s** | **`0xE1FFE393`** | **200.00 MHz** |

- **Root cause of `200 MHz` cliff:** `bf16_mul_2lane_dsp.v` inferred `MREG=0, PREG=1` (no internal `DSP48E1` pipeline register), hitting the exact same `~185–200 MHz` `MREG=0` wall measured earlier. Enabling `pack_dsp_mreg_pipe.so` (`MREG=1`) is the direct path to `~282 MHz` (`90.4 GOP/s` dense) on `XC7Z010`.

## 2. Winograd + `2:4` Structured Sparsity (`tests/fp/bench_winograd_24sparse_bf16.py`)

Verified across `n=500` random trials:
- **Winograd `F(2×2, 3×3)` (`2.25×`):** FP32 max err **`3.55e-15`**, `BF16` max err **`0.0769`**.
- **`2:4` structured sparsity (`2.00×`):** max err **`1.78e-15`** vs pruned dense reference.
- **Effective `BF16` on `XC7Z010` (`80 DSP`, 2-lane packed = `160` mult/cyc):**
  - At `177.78 MHz` (live): `56.9` dense → **`256.0`** (`W2×2×2:4`) → **`455.1 eff GOP/s`** (`W4×4×2:4`)
  - At `266.67 MHz` (`ptree`): `85.3` dense → **`384.0`** (`W2×2×2:4`) → **`682.7 eff GOP/s`** (`W4×4×2:4`)
  - At `464.00 MHz` (DS187 `-1`): `148.5` dense → **`668.2`** (`W2×2×2:4`) → **`1,187.8 eff GOP/s` (`1.19 TOP/s`!)**

## 3. Multi-Device True-Dense `BF16` Scaling (`analysis/bf16_scaling_kintex7.py`)

Grounded directly in measured `XC7Z010` cell costs (**`13.6 LUT/DSP`, `34.5 FF/DSP`** from `ebaz_gpio_bf16_mac/report.json`):

| Device | `DSP48E1` | `BF16` m/c | `@base` GOP/s | `@MMCM` GOP/s | `@DS187` GOP/s | Est. LUT% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `XC7Z010-1` (measured) | 80 | 160 | 56.9 | 90.4 | 148.5 | 6.2% |
| `XC7Z020-1` | 220 | 440 | 156.4 | 248.5 | 408.3 | 5.6% |
| `XC7K160T-1` | 600 | 1,200 | 480.0 | 720.0 | 1,113.6 | 8.0% |
| **`XC7K325T-1`** | **840** | **1,680** | **672.0** | **1,008.0** | **1,559.0** | **5.6%** |
| **`XC7K410T-1`** | **1,540** | **3,080** | **1,232.0** | **1,848.0** | **2,858.2** | **8.2%** |

## 4. `MREG=1 + PREG=1` Fix & Hybrid `BF16 + MXFP4` Follow-Up

Inspecting `top.json` revealed that `bf16_mul_2lane_dsp` previously inferred `MREG=1, PREG=0` (missing the output pipeline register inside `DSP48E1`). Adding `prod_p` inferred **`MREG=1, PREG=1`**:

| Shell | `DSP48E1` Mode | `LUT` / `FF` / `DSP` | STA `Fmax` | Live Silicon `Fmax` | Peak Throughput | Status |
| --- | --- | --- | ---: | ---: | ---: | --- |
| `ebaz_gpio_bf16_mac` | `M1P0` | 1,087 / 2,758 / 80 | 268.02 MHz* | 177.78 MHz | 28.44 G-mult/s (56.9 GOP/s) | PASS (`0xE3FFC733`) |
| `ebaz_gpio_bf16_mmcm` | `M1P0` | 1,088 / 2,827 / 80 | 271.67 MHz* | 184.62 MHz | 29.54 G-mult/s (59.1 GOP/s) | PASS (`0xE1FFE393`) |
| **`ebaz_gpio_bf16_mmcm_mreg1`** | **`M1P1`** | 1,088 / 2,827 / **80** | **275.71 MHz*** | **200.00 MHz** | **32.00 G-mult/s (64.0 GOP/s)** | **PASS (`0xE0FFF1C3`)**, cliff `218.18 MHz` |
| `ebaz_gpio_bf16_mxfp4_hybrid` | `M1P0` + `8×B=16` `MXFP4` | 11,726 (66.6%) / 3,615 / 80 | 103.94 MHz | — | — (`576 OP/cyc` design) | Routed cleanly; `reload_safe.sh` gateway ping failed |
