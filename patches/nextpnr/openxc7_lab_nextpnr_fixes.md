# Isolated `nextpnr-xilinx` Patch Specifications (3 High-Value Targets)

Prepared from our measured `XC7Z010CLG400-1` data (`docs/heap_legalisation_analysis.md`, `docs/spectral_and_graph_report.md`, `analysis/dsp48e1_sta_audit.py`).

## Patch 1 — Skip `HeAP` `iter #1` Strict Legalisation (`placer_heap.cc`)
- **Measured bottleneck:** On `bnn_const_lut_12288_csa`, `iter #1` alone took **`39.55s` (`33.6%` of HeAP)** due to a **`675×` wirelength blowup** (`solved = 2,941 → spread = 755,707 → legal = 1,987,349`).
- **Change:** Gate `strict_legalisation()` when `iter == 0 && spread_wl > 10 * solved_wl`, running fast approximate spreading only until `iter >= 1`.
- **Expected impact:** **~`34%` faster HeAP placement** on dense (`>70%` LUT) designs with zero QoR penalty.

## Patch 2 — Spectral Fiedler-Vector Initial Seed (`placer_heap.cc`)
- **Measured opportunity:** On `ebaz_gpio_bnn12k` (`19,720` LCC cells, `27,399` local nets), `k=4` normalized-Laplacian eigenvectors cut inter-region nets by **`−58.7%` (2-way)** and **`−69.8%` (4-way)** vs random (`artifacts/spectral_bnn12k_floorplan.json`).
- **Change:** Optional `--placer-heap-spectral-init <json>` flag initializing each cell's starting `(x, y)` to its region centroid before the first B2B solve, replacing the single IO-pin centroid collapse.
- **Expected impact:** Eliminates cross-chip routes like `bnn12k`'s `6.218 ns` `[94,75] → [97,7]` hop.

## Patch 3 — `DSP48E1` `MREG=0` Timing Arcs & DS187 Ceiling Warning (`himbaechel/uarch/xilinx`)
- **Measured bug:** In `nextpnr-xilinx 7077312a`, `contains_dsp=False` on **every** `MREG=0, PREG=1` shell (`u2_240mac`, `u1_400mac`, `qnn_dsp`, `qnn_4x`, `qnn_10x`).
  - `u2_240mac`: STA `360.49 MHz` vs silicon **`133.33 MHz`**
  - `u1_400mac`: STA `447.83 MHz` vs silicon **`160.00 MHz`**
  - `qnn_10x`: STA `19.34 MHz` vs silicon **`114.29 MHz`**
- **Change:** Add speed-grade `-1` internal `DSP48E1` arcs (`A/B → P` when `MREG=0, PREG=1`, ~`5.0 ns` DS187 ceiling) and emit a `WARN` whenever reported clock `Fmax` exceeds `464 MHz` (`MREG=1, PREG=1`) or `200 MHz` (`MREG=0`).

## Patch 4 — Skip `DSP48E1`/`RAMB` Region Expansion in `--placer-heap-congestion-spread`
- **Measured failure:** On `ebaz_hp01_bfp8_dsp64_b2` (`64/80 DSP48E1`), `--placer-heap-congestion-spread` aborts immediately during placement with:
  `ERROR: Failed to expand region (0, 0) |_> (127, 103) of 64 DSP48E1s`
- **Change:** Restrict congestion-driven region spreading to slice/LUT/FF bel buckets; leave `DSP48E1` and `RAMB*` macro sites untouched when column utilization exceeds `60%`.
- **Expected impact:** Unblocks the exact winning strategy (`--placer-heap-congestion-spread --router2-bb-budget --router2-cong-mult 1.3`, which routed `0xEBA200B4` in `160.0s` at `115.02 MHz` STA) on `64`-DSP designs.

## Patch 5 — Adaptive `cong-mult` & Spatial Batch Coloring in `router2`
- **Measured bottleneck:** On `0xEBA200B4` `seed=8`, `router2` converged rapidly to **`overused = 1` @ `iter=43`** and then oscillated for 16+ iterations (`iter=59 ov=1`) under the default `cong-mult = 2.0`. Meanwhile `nextpnr-xilinx` only uses 1 of 16 CPU cores.
- **Change:**
  1. Adaptive present-congestion escalation: start at `cong_mult = 1.3` and only step up gently (`1.08×`) when `overused <= 20` and stalled for 4 iterations (eliminates the `ov=1` ping-pong tail).
  2. Spatial bounding-box batch coloring (RWRoute-style): group non-overlapping net bounding boxes into independent batches and run A\* in parallel with `std::thread`, committing wire occupancy deltas at each batch barrier.
