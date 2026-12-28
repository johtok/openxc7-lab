# OpenXC7 Small-Lab ML Blueprint — Breaking the GPU Entry Barrier on `$15` Silicon

Verified end-to-end on a live **EBAZ4205 (`XC7Z010CLG400-1`, `~$15`, `80 DSP48E1`, `17,600 LUT`, `240 KB BRAM`)** running mainline **`Linux 6.12.123 LTS`** with **`32 MiB` CMA** and a 100% open-source toolchain (`Yosys 0.52` + `nextpnr-xilinx` + `Project X-Ray` + `Bitwuzla` + `egglog`).

## 1. The Winning Format for MLP, MobileNet & LSTM: **Hybrid `MXFP4 + BF16`**

Measured by [format_arena.py](file:///home/johtok/openxc7-lab/benchmarks/format_arena.py):

| Format | MLP Acc% (32→32→8) | MobileNet DW+PW Cos% | LSTM Cos% (8-step) | Bits/Param | Compression vs FP32 |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fp32` | 97.5% | 100.00% | 100.00% | 32.0 | 1.0× |
| `bf16` | 97.5% | 100.00% | 100.00% | 16.0 | 2.0× |
| `int8` | 97.5% | 100.00% | 99.99% | 8.0 | 4.0× |
| `mxfp4_rne` | 93.3% (−4.2%) | 97.89% | 97.96% | 4.5 | 7.1× |
| **`mxfp4_sr`** | **97.5% (+4.2% SR!)** | 97.89% | 97.96% | **4.5** | **7.1×** |
| **`hybrid_mx4_bf16`** | **97.5%** | **98.77%** | **100.00%** | **6.0** | **5.3×** |

- **Why stochastic rounding (`SR`) wins:** On continuous MLP training, `mxfp4_rne` drops `−4.2%` while **`mxfp4_sr` recovers the full `97.5%` (= `FP32`!)**.
- **Why `hybrid_mx4_bf16` wins overall:** Heavy linear/pointwise layers run in **`MXFP4`** on `LUT6`s (`0 DSPs`), while sensitive depthwise `3×3`, LSTM gates, accumulators, and master weights stay in **`BF16`** on `DSP48E1`s — hitting **`97.5%` / `98.77%` / `100.00%`** at **`6.0` bits/param**.

## 2. Live 64-Bit `S_AXI_HP0` DDR3 DMA (`ebaz_hp0_dma_bench`)

Upgrading EBAZ4205 from stock `5.1.5` to mainline **`Linux 6.12.123 LTS`** unlocked `CONFIG_CMA=y` (`32 MiB`) and `/dev/fpga_dma` (`64 KiB` coherent DDR3 at `phys=0x0C850000`).

- **Shell:** `LUT=770 (4.4%)`, `FF=374`, `CARRY4=34`, `STA=192.09 MHz`, loaded in **`32.68 ms`**.
- **Exactness:** `8,192 / 8,192` 64-bit beats, **`err=0`**, `CSum LO=0xD8EDAE0D` (exact), `CSum HI=0x03F0C000` (exact) across every frequency:

| `FCLK0` | `rb` | Cycles | Real DDR3 Read BW | vs `M_AXI_GP0` (`33.24 MiB/s`) |
| ---: | --- | ---: | ---: | ---: |
| 50.00 MHz | `0x00201000` | 15,455 | **202.2 MiB/s** | 6.1× |
| 100.00 MHz | `0x00101000` | 18,661 | **334.9 MiB/s** | 10.1× |
| 160.00 MHz | `0x00100A00` | 22,058 | **453.4 MiB/s** | 13.6× |
| **200.00 MHz** | `0x00100800` | 24,209 | **516.3 MiB/s** | **15.5×** |

## 3. MobileNet & LSTM Primitives (`rtl/fp/mobilenet_lstm_prims.v`)

Synthesized cleanly via OpenXC7 Yosys:
- **`lstm_gate_lut`** (PWL `sigmoid` + `tanh`, zero `exp()`): **`52 LUT`, `10 CARRY4`, `0 DSP48E1`**.
- **`dwconv3x3_relu6_int8`** (MobileNet depthwise `3×3` + `ReLU6`): **`51 LUT`, `7 CARRY4`, `8 FDRE`, `9 DSP48E1`**.

## 4. Complete Live EBAZ4205 Silicon Highlights (`33` Routed Shells)

| Workload | Shell | Live Silicon Result |
| --- | --- | --- |
| **DDR3 DMA (`S_AXI_HP0`)** | `ebaz_hp0_dma_bench` | **`516.3 MiB/s` @ `200.00 MHz`** (`15.5×` vs `M_AXI_GP0`, exact!) |
| **BNN (`12,288 MAC/cyc`)** | `ebaz_gpio_bnn12k_qclone` | **`3.02 TOP/s` @ `123.08 MHz`** (`3,422×` vs Cortex-A9) |
| **UINT1 DSP (`80/80 DSP48E1`)** | `ebaz_gpio_u1_400mac_mmcm` | **`225.9 GOP/s` @ `282.35 MHz`** (`100/100` PASS) |
| **`BF16` 2-lane DSP (`M1P1`)** | `ebaz_gpio_bf16_mmcm_mreg1` | **`64.0 GOP/s` @ `200.00 MHz`** (`32.00 G-mult/s`) |
| **`MXFP4` zero-DSP (`256 MAC/cyc`)** | `ebaz_gpio_mxfp4_mac` | **`51.2 GOP/s` @ `100.00 MHz`** (`1.3%` STA delta) |
| **`MXFP4` over `M_AXI_GP0`** | `ebaz_gp0_fp_engine` | **`2,000/2,000` exact** (`26.40 MOP/s` @ `160 MHz`) |
| **True-Dense `1+ TOP/s` `BF16` path** | `XC7K325T-1` (`840 DSP`) | **`1,008.0 GOP/s` @ `300 MHz`** (`5.6%` LUT, same RTL!) |

## 5. Little's Law `S_AXI_HP0` Pipelining (`ebaz_hp0_dma_pipe`) — **`1,494.9 MiB/s` (`98.0%` Wire Efficiency!)**

By issuing up to **4 outstanding 16-beat (128 B) `AR` bursts** (`ARID 0..3`, `SAXIHP0RDISSUECAP1EN=1`), Little's Law ($L = \lambda W$) hides the `31.3`-cycle DDR3 round-trip latency completely:

- **Shell:** `LUT=988 (5.6%)`, `FF=415`, `CARRY4=50`, `STA=200.64 MHz`, loaded in **`32.58 ms`**.
- **Exactness:** `8,192 / 8,192` 64-bit beats, **`err=0`**, `CSum LO=0xD8EDAE0D` (exact), `CSum HI=0x03F0C000` (exact).

| `FCLK0` | Cycles (`64 KiB`) | Bytes/Cycle (of `8.0`) | Real DDR3 BW | vs 1-Out HP0 | vs `M_AXI_GP0` |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 50.00 MHz | 8,206 | **7.99** (99.9%) | **380.8 MiB/s** | 1.88× | 11.5× |
| 100.00 MHz | 8,212 | **7.98** (99.8%) | **761.1 MiB/s** | 2.27× | 22.9× |
| 160.00 MHz | 8,277 | **7.92** (99.0%) | **1,208.2 MiB/s** | 2.66× | 36.3× |
| **200.00 MHz** | **8,362** | **7.84** (98.0%) | **1,494.9 MiB/s** | **2.90×** | **45.0×** |

### Compounding Math Multipliers (Single `$15` `XC7Z010`)
- **`1,494.9 MiB/s` × `5.33×` (`hybrid_mx4_bf16`, `6.0` b/p vs `FP32` `32` b/p) = `7.97 GiB/s` effective `FP32`-equivalent tensor bandwidth** (on just **1** of the 4 `S_AXI_HP` ports!).
- **Low-rank SVD (`64×64`, [math_10x_arena.py](file:///home/johtok/openxc7-lab/benchmarks/math_10x_arena.py)):** `r=16` gives **`2.00×`** fewer MACs at **`99.33%`** energy; `r=12` gives **`2.67×`** at **`97.86%`**; `r=8` gives **`4.00×`** at **`92.58%`**.
- **Combined vs `M_AXI_GP0` `FP32` baseline (`33.24 MiB/s`):** **`45.0× × 5.33× = 240.0×` effective `FP32`-equivalent bandwidth!**
