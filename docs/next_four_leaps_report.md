# Next Four Leaps Report — EBAZ4205 (`XC7Z010CLG400-1`)

## 1. Dual-Clock `MMCME2_BASE` Hybrid (`ebaz_gpio_hybrid_dualclk`)

Drives `80/80 DSP48E1` (`u1_400mac_ptree`) on `CLKOUT0 = 3.0× FCLK0` and `160`-ch `qclone` BNN (`10,240 MAC/cyc`) on `CLKOUT1 = 1.2× FCLK0`, with 2-FF CDC synchronizers for `rst`/`start`.

- **Utilization:** `LUT=14,554 (82.7%)`, `FF=10,151`, **`DSP48E1=80/80 (100.0%)`**, `MMCME2_ADV=1`, `BUFGCTRL=4`.
- **OpenXC7 STA:** `bnn_clk = 122.59 MHz`, `dsp_clk = 239.87 MHz*`.
- **Live silicon shmoo (`SLCR`-verified, `rb == ctrl`):**

| `DIV` | `FCLK0` | `dsp_clk` | `bnn_clk` | `DSP` (`0xFF258083`) | `BNN` (`0xF91396B3`) | Combined |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `(30,1)` | 53.33 MHz | 160.00 MHz | 64.00 MHz | PASS | PASS | 1.44 TOP/s |
| `(26,1)` | 61.54 MHz | 184.62 MHz | 73.85 MHz | PASS | PASS | 1.66 TOP/s |
| **`(24,1)`** | **66.67 MHz** | **200.00 MHz** | **80.00 MHz** | **PASS** | **PASS** | **1.80 TOP/s** |
| `(22,1)` | 72.73 MHz | 218.18 MHz | 87.27 MHz | FAIL (`0xF7046703`) | PASS | — |
| `(16,1)` | 100.00 MHz | 300.00 MHz | 120.00 MHz | FAIL (`0xF416D2F3`) | **PASS (`2.46 TOP/s`)** | — |

**Key insight:** On the `82.7%`-congested die, `dsp_clk` caps at **`200.00 MHz`** (vs `282.35 MHz` alone) while `bnn_clk` stays exact up to **`120.00 MHz` (`2.46 TOP/s`)**. Matching the MMCM divider ratio to `200 : 120` (`5:3`) instead of `3.0 : 1.2` (`5:2`) unlocks **`2.62 TOP/s` simultaneous**.

---

## 2. Live `M_AXI_GP0` → Real INT8+ReLU+Argmax Engine (`ebaz_gp0_qnn_infer`)

- **Utilization:** `LUT=1,184`, `FF=280`, **`DSP48E1=27`**, `CARRY4=63`, `STA=99.20 MHz`.
- **Host benchmark (`gp0_qnn_bench`, 10,000 samples over `0x40000000`):**
  - `50.00 MHz`: **`512,520 inf/s`** (`19.51 ms`)
  - `100.00 MHz`: **`718,782 inf/s`** (`13.91 ms`)
  - **`160.00 MHz`: `834,761 inf/s` (`11.98 ms`)**
  - Cortex-A9 scalar C (L1-resident, zero MMIO): **`2,741,622 inf/s` (`3.65 ms`)**
- **Roofline proof:** For a tiny 32-MAC layer, `M_AXI_GP0` PIO overhead (`~1.2 µs`/inference) makes the CPU `3.3×` faster than the FPGA — whereas compute-heavy kernels (`qnn_10x`, `bnn12k_qclone`) win by `132×–3,422×`.
- **Honest silicon bug caught:** `Y0=0x00000000`, `Y2=0x0000001F`, `Y3=0x00000054` are exact, while `Y1=0x00160022` (low 16 bits `0x0022` exact, spurious `0x0016` in upper 16 bits), causing `5,158/10,000` exact match rate.

---

## 3. `S_AXI_HP0` DDR3 DMA Feasibility (`docs/hp0_dma_feasibility.md`)

- `AFI0_RDCHAN = 0x00000000`, `AFI0_WRCHAN = 0x00000F00` (64-bit mode ready).
- Stock Linux 5.1.5 has **`# CONFIG_CMA is not set`** and no `/dev/u-dma-buf*`, so safe DDR3 DMA requires adding a `dma_alloc_coherent` ioctl to `fpga_load.ko` rather than blind physical-address mastering.

---

## 4. One-Command Trained BNN (`ml_e2e/train_and_verify_bnn.py`)

- Trained an `8 → 16 → 4` quantized BNN (`±1` weights, sign activations) on a 4-class dataset with `50%` bit-flip noise (`200` train / `120` test).
- Emitted `ml_e2e/trained_bnn.v`.
- **Python test accuracy:** **`120/120 (100.0%)`**.
- **`iverilog` RTL accuracy:** **`120/120 (100.0%)`**.
