# Four Focused Silicon & Toolchain Leaps — EBAZ4205 (`XC7Z010CLG400-1`)

All four approved leaps were built through OpenXC7 (`nextpnr-xilinx 7077312a`), loaded onto the live EBAZ4205 (`SLCR`-unlocked `0xF8000008 = 0xDF0D` with `rb == ctrl` readback checks on every divider step), and verified against hardware responses.

## 1. Live `M_AXI_GP0` → `BRAM` Linux Accelerator (`ebaz_gp0_bram_stream`)

- **Shell:** `LUT=368`, `FF=227`, **`RAMB18E1=1` (`0 DRAM`)**, `CARRY4=20`, `STA=209.29 MHz`.
- **PS7 check:** `LVL_SHFTR=0x0000000F`, `FPGA_RST=0x00000000`, `GPIO=0xD0000033` (`fclk_resetn[0]=1, gp0_aresetn=1`).
- **Load:** `33.01 ms` (`load rc=0 state=operating`), `Design ID=0xEBA20010`, `Version=0x00010000`.
- **Host benchmark (`hardware/fpga_load/gp0_stream_bench`):**

| `FCLK0` | `rb` | Cycles | Checksum | Elapsed | Throughput |
| ---: | --- | ---: | --- | ---: | ---: |
| 50.00 MHz | `0x00201000` | 256 | `0xC1D0F581` | 0.056 ms | 17.35 MiB/s |
| 100.00 MHz | `0x00101000` | 256 | `0xC1D0F581` | 0.041 ms | 23.92 MiB/s |
| 160.00 MHz | `0x00100A00` | 256 | `0xC1D0F581` | 0.033 ms | 29.64 MiB/s |
| **200.00 MHz** | `0x00100800` | 256 | `0xC1D0F581` | **0.029 ms** | **33.24 MiB/s** |

Checksum `0xC1D0F581` matches the software reference (`0x49D0F581 ^ 0x88000000`, accounting for synchronous `mem_q` preload of `mem[0]`) on all 256 words across every frequency.

---

## 2. Hybrid `LUT + DSP` Array (`ebaz_gpio_hybrid_lut_dsp`)

Simultaneously runs a `160`-channel `qclone` BNN (`10,240 MAC/cyc` in fabric LUTs) and `80/80 DSP48E1` (`400 MAC/cyc`, `MREG=1 + ptree`) = **`10,640 MAC/cyc` (`21,280 OP/cyc`)** on a single clock.

- **Utilization:** `LUT=14,504 (82.4%)`, `FF=10,047`, **`DSP48E1=80/80 (100.0%)`**, `CARRY4=322`, `STA=104.00 MHz`.
- **Live silicon shmoo (`golden=0xFBDBFD73`):** `50.00`, `100.00`, and **`114.29 MHz` (`2.43 TOP/s`)** PASS; fails at `123.08 MHz` (`0xFCE72493`).
- **Takeaway:** Sharing one clock forces the 80 DSPs down from `282.35 MHz` to `114.29 MHz` — motivating a dual-clock `MMCME2_BASE` (`CLKOUT0=282 MHz` for DSP, `CLKOUT1=123 MHz` for LUT BNN).

---

## 3. On-Chip `MMCME2_BASE` Fine Sweep (`ebaz_gpio_u1_400mac_mmcm`)

Added `MMCME2_BASE` (`CLKFBOUT_MULT_F=12.0`, `CLKOUT0_DIVIDE_F=4.0` → `3.0× FCLK0`) driving `u1_400mac_ptree` (`80/80 DSP48E1`, `M1P1`) to sweep right through the `266.67 → 320.00 MHz` `IO_PLL` integer-divider blind gap.

- **Utilization:** `MMCME2_ADV=1`, `DSP48E1=80/80`, `LUT=913`, `FF=702`, `BUFGCTRL=3`, `STA=420.70 MHz*`.

| `DIV` | `FCLK0` | `VCO` | `dsp_clk` | Throughput | Readback | Status |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| `(20,1)` | 80.00 MHz | 960.0 MHz | 240.00 MHz | 192.0 GOP/s | `0xFF258083` | PASS |
| `(19,1)` | 84.21 MHz | 1010.5 MHz | 252.63 MHz | 202.1 GOP/s | `0xFF258083` | PASS |
| `(18,1)` | 88.89 MHz | 1066.7 MHz | 266.67 MHz | 213.3 GOP/s | `0xFF258083` | PASS |
| **`(17,1)`** | **94.12 MHz** | **1129.4 MHz** | **282.35 MHz** | **225.9 GOP/s** | **`0xFF258083`** | **PASS (`100/100`)** |
| `(16,1)` | 100.00 MHz | 1200.0 MHz | 300.00 MHz | 240.0 GOP/s | `0xFFA78CA3` | FAIL (cliff) |
| `(15,1)` | 106.67 MHz | 1280.0 MHz | 320.00 MHz | 256.0 GOP/s | `0xFDA14F53` | FAIL |

**New all-time `DSP48E1` silicon record:** **`282.35 MHz` (`112.94 GMAC/s`, `225.9 GOP/s`, `+76.5%` vs `160 MHz`)**.

---

## 4. Silicon-Calibrated `DSP48E1` STA Model (`analysis/dsp48e1_sta_calibrated.py`)

Calibrated `nextpnr-xilinx 7077312a` against all silicon-measured shells (saved to `results/dsp48e1_sta_calibrated.json`):
- **Pure-fabric shells (`n=4`):** `MAE = 2.90%` (`nextpnr` STA is accurate).
- **Registered `u1/u2` DSP shells (`n=6`):** raw STA is wildly optimistic (`+49%` to `+180%` error) because `DSP48E1` internal arcs are missing. Mode-specific silicon ceilings (`M0P1`/`M1P1_unpipe = 160.0 MHz`, `M1P1_ptree = 282.35 MHz`) collapse error dramatically.
- **Multi-cycle `qnn_*` shells (`n=4`):** raw single-cycle STA is wildly pessimistic (`18.8–27.5 MHz` vs `114–160 MHz` live silicon) because the workloads execute over multiple cycles between `start` and `done`.
