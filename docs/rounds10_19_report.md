# Rounds 10–19 Optimization Suite — Most Notable Results

Executed end-to-end by [rounds10_19_suite.py](file:///home/johtok/openxc7-lab/benchmarks/rounds10_19_suite.py) and synthesized via OpenXC7 Yosys from [rounds10_19_hw.v](file:///home/johtok/openxc7-lab/rtl/fp/rounds10_19_hw.v).

## Complete Summary Table (Rounds 10–19)

| Round | Theme | Mode | Measured Result |
| --- | --- | --- | --- |
| **10** | `DCT-II` (`4×` prune) & `CountSketch` (`8×`) | `[APPROX]` | `DCT` SNR **`23.49 dB`**; `CountSketch` cosine err **`0.0031`** |
| **11** | `Conv3×3` SVD (`32×32`, `r=8`) | `[APPROX]` | **`3.60×` fewer MACs**, **`95.92%`** Frobenius energy kept |
| **12** | Monarch structured FC (`64×64`, `b=8`) | `[EXACT]` struct | **`4,096 → 1,024 MACs` (`4.00×` speedup)** |
| **13** | Activation approximations | `[APPROX]` | `hard_sigmoid` err **`0.0759`**; `GELU (1.702x)` err **`0.0203`** |
| **14** | 4-bit Gaussian codebooks | `[APPROX]` | **`NF4 11.51%`**, **`E2M1 12.38%`**, `INT4 16.57%`, `PoT 19.61%` |
| **15** | Canonical Huffman on `E8M0` exponents | **`[EXACT]`** | **`8.00 → 2.80` bits/exp (`2.85×` lossless!)** |
| **16** | `Kahan` compensated `BF16` master updates | **`[EXACT*]`** | **`err 0.20000 → 0.00313` (`63.9×` more accurate!)** |
| **17** | Early-exit confidence gating (`≥ 0.80`) | `[APPROX]` | `37.9%` exit at Layer 1 → **`1.40×` avg speedup** |
| **18** | Carry-free `RNS {251, 253, 255}` | **`[EXACT]`** | **`500/500` exact CRT**, dynamic range **`16,193,265`** |
| **19** | OpenXC7 Yosys RTL primitives | **`[EXACT]`** | `hard_sigmoid`: **`6 LUT, 0 DSP`** · `rns_mod255`: **`17 LUT, 5 C4, 0 DSP`** · `pot_mul`: **`47 LUT, 4 C4, 0 DSP`** · `kahan_16`: **`64 LUT, 12 C4, 32 FF`** |

## Top 4 Most Notable Breakthroughs
1. **Round 16 — `Kahan` `BF16` eliminates training stall (`63.9×` lower error):** On `2,000` tiny `1e-4` updates to `w=1.0` (exact `1.20000`), naive `BF16` froze at **`1.00000`** (`err=0.20000`) while `Kahan` tracked **`1.20312`** (`err=0.00313`) — allowing pure `BF16` training without `FP32` master weights!
2. **Round 15 — Lossless `E8M0` Huffman (`2.85×`):** Cuts `MXFP4` block-exponent overhead from `0.50 → 0.175` bits/param with zero error.
3. **Round 14 — `E2M1` (`MXFP4`) beats uniform `INT4` by `4.2` points** (`12.38%` vs `16.57%`) on Gaussian weights (`NF4` edges out `E2M1` at `11.51%`).
4. **Round 19 — `hard_sigmoid_q44` costs literally `6 LUTs, 0 DSP, 0 CARRY4`**, making LSTM/MobileNet nonlinearities effectively free on `XC7Z010`.
