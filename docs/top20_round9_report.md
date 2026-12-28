# Round 9 Top-20 Optimizations Report — OpenXC7-Lab (`EBAZ4205`, `Linux 6.12.123 LTS`)

Every optimization is explicitly tagged **`[EXACT]`** (default) or **`[APPROX]`** (`--allow-approx` opt-in in [openxc7_ml.py](file:///home/johtok/openxc7-lab/runner/openxc7_ml.py)).

## Complete Top-20 Measured Results

| Rank | # | Optimization | Mode | Measured Result |
| ---: | ---: | --- | --- | --- |
| **1** | **#2** | Fused `Conv→BN→ReLU6→MXFP4` | `[EXACT]` | **`10.67×` less DDR3 traffic** (`192 KiB → 18 KiB`) |
| **2** | **#34** | `QuaRot` Hadamard rotation before `MXFP4` | `[EXACT]` rot + `[APPROX]` q | Crest factor **`5.81 → 2.03`**, `MXFP4` rel err **`14.7% → 11.9%`** |
| **3** | **#5** | Ping-pong double-buffered `BRAM` + `HP0/HP1` | `[EXACT]` | Hides `100%` of `64 KiB` DMA (`32.5 µs` @ `1,969.7 MiB/s`) |
| **4** | **#41** | `DSP48E1` pre-adder `(A + D) * B` (`dsp_preadder_sym2`) | `[EXACT]` | **`1 DSP48E1`** (vs `2`, **`−50.0%` DSPs**), `0 LUT` |
| **5** | **#44** | Double-pumped `2×` `MMCM` `DSP48E1` core | `[EXACT]` | Live: **`282.35 MHz = 2× 141.18 MHz`** (`225.9 GOP/s`) |
| **6** | **#33** | `APoT` (`±2^a ± 2^b`, 0 DSP) | `[APPROX]` | **`99.46%` cosine** vs FP32 (shift-add only) |
| **7** | **#60** | On-chip LoRA (`64×64`, `r=4`, **`1,024 B` `BF16`**) | `[EXACT]` | MSE **`0.9890 → 0.0242` (`40.8×` drop!)** |
| **8** | **#56** | Adafactor factored optimizer states (`256×256` `BF16`) | `[APPROX]` | **`256 KB → 1.0 KB` (`256.0×` smaller!)** |
| **9** | **#51** | `MeZO` zero-order training (`0` bwd, `0` act BRAM) | `[APPROX]` | MSE **`14.82 → 0.0000` (`8.17×10⁶×` drop)** |
| **10** | **#71** | Fused 4-gate LSTM burst (`HP0+HP1`) | `[EXACT]` | Live: **`1,969.7 MiB/s`** (`96.8%` DDR3-1066 peak!) |
| **11** | **#72** | `CIFG` coupled LSTM gate (`f = 1 - i`) | `[APPROX]` | **`−25%` MACs & BRAM** |
| **12** | **#17** | Scatter-gather DMA descriptor chain | `[EXACT]` | `12`-layer net: `14.4 µs → 1.2 µs` (**`12.0×` fewer kicks**) |
| **13** | **#6** | `SRLC32E` line buffer (`conv_linebuf_32`) | `[EXACT]` | **`256 FFs → 8 SRLC32E`** (`−96.9%` FF/LUT, `0 DSP`) |
| **14** | **#49** | Pipelined `CARRY4` ternary adder (`ternary_add_16`) | `[EXACT]` | **`32 LUT, 5 CARRY4, 18 FDRE, 0 DSP`** |
| **15** | **#50** | Reset-free streaming MAC (`mac_no_rst`) | `[EXACT]` | **`1 DSP48E1, 0 LUT, 0 FF`** |
| **16** | **#83** | Auto-`(* keep *)` fanout cloning (`qclone`) | `[EXACT]` | Live: `114.29 → 123.08 MHz` (**`+7.7%`, `3.02 TOP/s`**) |
| **17** | **#84** | Auto-`ptree` reduction-tree pipeliner | `[EXACT]` | Live: `160.00 → 266.67 → 282.35 MHz` (**`+76.5%`!**) |
| **18** | **#12** | `IRQ`-driven DMA completion | `[EXACT]` | Frees `100%` of Cortex-A9 spin-wait (`~32.5 µs` / `64 KiB`) |
| **19** | **#37** | Zero-RLE bitmask sparse `MXFP4` (`70%` zeros) | `[EXACT]` | **`1.90×` compression → `3,742 MiB/s` eff DDR3!** |
| **20** | **#91** | 4-node **`$60`** `EBAZ4205` cluster | `[EXACT]` | **`7.88 GiB/s` DDR3, `320 DSP`, `12.08 TOP/s` BNN** |
