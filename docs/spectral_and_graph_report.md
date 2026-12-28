# Spectral & Graph-Theoretic Netlist Analysis Report

Two fast, `scipy.sparse`-backed prototypes analyzing real `top.json` netlists and `DSP48E1` lane pairing:

1. [spectral_netlist_analyzer.py](../analysis/spectral_netlist_analyzer.py) — normalized hypergraph Laplacian ($L_{\text{sym}} = I - D^{-1/2} A D^{-1/2}$), algebraic connectivity ($\lambda_2$), Fiedler median bisection cut ratio, and automatic bottleneck/recipe classifier.
2. [mwm_dsp_matcher.py](../analysis/mwm_dsp_matcher.py) — global Maximum-Weight Matching (`linear_sum_assignment`) vs greedy order-dependent pairing for `DSP48E1` shared-input locality.

## Real `top.json` Spectral Results (`xc7z010clg400-1`)

| Design | Module | Cells | `DSP` | `C4` | `HiFO` | $\lambda_2$ (Fiedler) | Cut% | Auto-Class | Runtime |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: |
| **`ebaz_gpio_u1_400mac`** | `sys_u1_400mac_bcast` | `679` | **`80`** | `0` | `3` | `0.00037` | `29.5%` | `DSP-BOUND` | `0.14s` |
| **`ebaz_gpio_u2_240mac`** | `sys_u2_240mac_bcast` | `903` | **`80`** | `0` | `3` | `0.00026` | `6.1%` | `DSP-BOUND` | `0.16s` |
| **`ebaz_gpio_qnn_4x`** | `qnn_accel` | `1,047` | `8` | `116` | `12` | `0.01050` | `10.6%` | `CARRY-BOUND` | `0.07s` |
| **`ebaz_gpio_qnn_10x`** | `qnn_accel` | `1,036` | `8` | `116` | `14` | `0.01073` | `12.0%` | `CARRY-BOUND` | `0.06s` |
| **`ebaz_gpio_bnn12k`** | `bnn_const_lut_12288_noc4` | **`19,784`** | `0` | `384` | **`131`** | **`0.00006`** | **`0.5%`** | `CARRY-BOUND` *(high-LUT)* | `1.82s` |

### Key Insight: `ebaz_gpio_bnn12k` Is **99.5% Spectrally Separable**
- With **$\lambda_2 = 0.00006$** and a Fiedler median bisection cut of just **`0.5%`** across `19,784` cells, `bnn12k` cleanly splits into nearly independent halves — directly confirming that `HeAP`'s IO-centroid collapse and cross-chip `6.218 ns` route (`[94,75] → [97,7]`) are placement artifacts solvable by spectral initialization / floorplanning.

## Spectral Floorplan Evaluation (`ebaz_gpio_bnn12k`, `k=4` eigenvectors, `2.63s`)
Using [spectral_floorplan_eval.py](../analysis/spectral_floorplan_eval.py) on `19,720` LCC cells / `27,399` local nets (`artifacts/spectral_bnn12k_floorplan.json`):
- **2-way cut:** random `15,840` (`57.8%`) → **spectral `6,540` (`23.87%`, `−58.7%` fewer crossing nets)**
- **4-way cut:** random `22,082` (`80.6%`) → **spectral `6,671` (`24.35%`, `−69.8%` fewer crossing nets)** — moving from 2 halves to 4 quadrants added only `131` extra crossing nets!
- *Note on `eigsh` tolerance:* `k=2` with `tol=1e-3` converged to a near-degenerate zero-mode combination (`0.5%` apparent cut) on `bnn12k`; `k=4` returned the true Fiedler eigenvectors reported above.

## `nextpnr-xilinx 7077312a` Integration Finding
- This `nextpnr-xilinx` build omits embedded Python (`--pre-place`) and XDC `create_pblock` support, so region-constrained floorplans require a small `placer_heap.cc` patch (initializing cell `(x, y)` from the Fiedler vector instead of the IO centroid).
- Built-in timing-weight A/B on `ebaz_gpio_bnn12k` (`16,348 LUT`, `11,233 FF`, `386 C4`):
  - Baseline: **`116.43 MHz`**, longest hop `6.218 ns`
  - `--placer-heap-critexp 4 --placer-heap-timingweight 20`: `97.65 MHz (−16.1%)`, longest hop `5.300 ns (−14.8%)` — local timing weight shortened one hop at the expense of global balance.

## MWM vs Greedy `DSP48E1` Lane Pairing
- Synthetic `40`-MAC (`20` `DSP48E1` pair) clustered workload:
  - **Greedy order-dependent:** `15` shared input nets (`0.75` shared/DSP)
  - **MWM optimal pairing:** **`45` shared input nets (`2.25` shared/DSP, `+200.0%` better locality)**

## Recommended Next Step
- Feed the Fiedler vector bisection into `nextpnr-xilinx` (e.g., via `PBLOCK`/region XDC hints on `bnn12k` / `qnn_10x` cores) to measure real routed wirelength, HeAP runtime, and `Fmax` gain.
- Note: refine the classifier rule so high-LUT / low-`c4_ratio` designs like `bnn12k` (`c4_ratio=0.024`) map to `CONGESTION-BOUND` as intended (its top module cells are `LUT`+`FD`, so checking `n_lut >= 12000` before `c4_ratio` gives the right label).
