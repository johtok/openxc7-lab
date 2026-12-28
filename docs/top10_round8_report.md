# Top-10 Math Optimizations Report (Exact vs `--allow-approx`) — EBAZ4205 (`Linux 6.12.123 LTS`)

All non-exact optimizations are now explicitly gated behind `--allow-approx` in [openxc7_ml.py](file:///home/johtok/openxc7-lab/runner/openxc7_ml.py) (default: **exact-only**).

## 1. `[EXACT]` Dual-Port `S_AXI_HP0 + S_AXI_HP1` Striped DDR3 DMA (`ebaz_hp01_dma_pipe`)

- **Shell:** `LUT=1,271 (7.2%)`, `FF=515`, `CARRY4=89`, `STA=130.50 MHz`, loaded in **`33.66 ms`**.
- **Exactness:** `8,192 / 8,192` 64-bit beats, **`err=0`**, `CSum LO=0x7E650000` (**EXACT**), `CSum HI=0x03F0C000` (**EXACT**).

| `FCLK0` | Cycles (`64 KiB`) | Bytes/Cycle (of `16.0`) | Real DDR3 BW | vs Single `HP0` | vs `M_AXI_GP0` |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 50.00 MHz | 4,113 | **15.93** (99.6%) | **759.8 MiB/s** | 1.99× | 22.9× |
| 100.00 MHz | 4,122 | **15.90** (99.4%) | **1,516.3 MiB/s** | 1.99× | 45.6× |
| **160.00 MHz** | **5,077** | **12.91** (80.7%) | **1,969.7 MiB/s** | **1.63×** | **59.3×** |

- **Physical DDR3-1066 saturation:** The `$15` EBAZ4205's 16-bit DDR3-1066 controller peaks at `2,034 MiB/s` (`2,133 MB/s`) — **`1,969.7 MiB/s` hits `96.8%` of the entire chip's physical DRAM ceiling!**
- **With `hybrid_mx4_bf16` (`5.33×` vs FP32):** **`10.50 GiB/s` effective `FP32`-equivalent tensor bandwidth (`315.9×` vs `M_AXI_GP0` `FP32`!)**
- **Note:** `200.00 MHz` timed out cleanly because `ebaz_hp01_dma_pipe` had `STA=130.50 MHz`.

## 2. `[EXACT]` Formal & Algebraic Proofs ([top10_math_verify.py](file:///home/johtok/openxc7-lab/benchmarks/top10_math_verify.py))
- **3-lane `INT4` `DSP48E1` packing** ([int4_3lane_dsp.v](file:///home/johtok/openxc7-lab/rtl/fp/int4_3lane_dsp.v)): **Bitwuzla `UNSAT`** across ALL `65,536` combos (`80 DSPs → 240` mults/cyc!).
- **BatchNorm folding:** max abs err **`1.42e-14`**.
- **SmoothQuant diagonal scaling invariance** ($XW = (Xs^{-1})(sW)$): max abs err **`2.44e-15`**.

## 3. `[APPROX, --allow-approx]` Event-Driven Delta-LSTM (64-step smooth sensor stream)

| Threshold `ε` | Skipped MACs | Speedup | Cosine Fidelity |
| ---: | ---: | ---: | ---: |
| `0.02` | 18.6% | 1.23× | **99.99%** |
| `0.05` | 46.3% | 1.86× | **99.90%** |
| `0.10` | 73.6% | **3.79×** | **99.41%** |
| **`0.20`** | **89.1%** | **9.14×** | **97.67%** |
