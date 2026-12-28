# `nextpnr-xilinx` HeAP Strict Legalisation Root-Cause Analysis

Measured on [bnn_const_lut_12288_csa.v](../benchmarks/micro/bnn_const_lut_12288_csa.v) (`16,286` Yosys LUT, `11,392` FF, `1,152` `CARRY4`, `xc7z010clg400-1`).

## Per-Phase Breakdown (`--threads 16 --parallel-refine --router2-bb-budget`)
- **Total HeAP Placer Time:** **`130.84s`**
  - Solving equations: `8.47s` (`6.5%`)
  - Spreading cells: `1.06s` (`0.8%`)
  - **Strict legalisation: `117.75s` (`90.0%`!)**
- **Iteration #1 alone:** `39.55s` (`33.6%` of all HeAP time!):
  - `wirelen solved = 2,941` → `spread = 755,707` → `legal = 1,987,349` (**`675×` wirelength blowup** on the very first iteration because all cells collapse onto the 4-pin centroid before being spiral-searched across full `SLICE`s!).

## Flag Sweep (Why Flags Alone Cannot Fix It)
| Config | `iter #1` `spread` | `iter #1` `legal` | HeAP Total | Strict Legalisation | `Fmax` |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Baseline (`beta=0.90`, 16t)** | `755,707` | `1,987,349` | **`130.8s`** | **`117.8s`** | **`146.41 MHz`** |
| `beta=0.50` (4t parallel) | `755,707` *(identical!)* | `1,987,349` *(identical!)* | `175.6s` | `158.3s` | `133.46 MHz` |
| `beta=0.75 + congestion-spread` (4t) | `573,593` | `2,037,769` | `205.2s` | `187.7s` | — |
| `beta=0.65 + alpha=0.20` (4t) | — | — | timeout `360s` | — | — |

## What *Actually* Worked (Measured)
- **Reducing `CARRY4` congestion in synthesis (`c12k` → `c12k_csa`):** cutting `CARRY4` from `1,728 → 1,152 (−33.3%)` cut strict legalisation from **`218.89s → 117.75s` (`1.86×` faster)**, total wall time **`497s → 250s` (`1.99×` faster)**, and boosted `Fmax` **`119.98 → 146.41 MHz` (`3.60 TOP/s`, `4,070.5×` vs Cortex-A9)**.

## Real Algorithmic Fixes for `nextpnr`'s `placer_heap.cc` (Future Patch)
1. **Free-BEL spatial index (KD-tree / per-row occupancy bitmap)** instead of linear spiral search over occupied `SLICE`s when density >70%.
2. **Skip/relax `strict_legalisation` on early iterations** (`iter #1`–`#2`) where cells start piled on an IO centroid (`spread / solved > 10×`) — saves **~34% of total HeAP time immediately**.
3. **Carry-chain-aware initial spreading** so `CARRY4` macro columns don't collide during legalisation.
