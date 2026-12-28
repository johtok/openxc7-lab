# Discrete Math & Linear Algebra Levers — Verified Results

All 5 mathematical levers implemented, formally/exhaustively verified, and benchmarked on real tools (`Yosys 0.52`, `iverilog 12.0`, `Bitwuzla`, `scipy`).

| # | Technique | File | Verified Measured Result |
| ---: | --- | --- | --- |
| **1** | **Winograd $F(2\times 2, 3\times 3)$ Conv2D + Gauss `cmul`** | [ml_winograd_conv3x3.v](../benchmarks/ml/ml_winograd_conv3x3.v) | **`200/200` exact**. Conv2D: **`36 → 16 DSP48E1 (−55.6%)`** *(+1,128 LUTs / 162 C4 transform)*. Complex mul: **`4 → 3 DSP48E1 (−25.0%)`** *(+17 LUT2 / +5 C4)* |
| **2** | **Method of Four Russians (`k=6` `LUT6` deduplication)** | [four_russians_bnn.py](../optimizer/four_russians_bnn.py) | On `192×64` BNN layer (`100/100` exact): random dense **`2,112 → 620 LUT6 (−70.6%)`**; structured/correlated **`2,112 → 493 LUT6 (−76.7%)`** |
| **3** | **Variable-stride mixed-precision `DSP48E1` lattice** | [lattice_mixed_dsp.py](../optimizer/lattice_mixed_dsp.py) | **`Bitwuzla` `UNSAT` (`15.23 ms`)**: **`UINT1@0(k=8) + UINT2@8(k=10) + UINT4@18(k=12) × UINT4 (T=15)`** — 3 *different-precision* MACs in **1 `DSP48E1`** (`A_top=22≤24`, `P_top=30≤48`) |
| **4** | **SPD Quadratic Placement Solve ($Lx = b$)** | [amg_spectral_placer.py](../analysis/amg_spectral_placer.py) | On `ebaz_gpio_bnn12k` (`19,720` LCC cells): CG `409` iters / `1,203.0 ms` → **Jacobi-PCG `310` iters (`1.32×` fewer) / `1,000.7 ms` (`1.20×` faster)**, `rel_res = 8.76e-06` |
| **5** | **Leiserson-Saxe Retiming (Bellman-Ford, pinned I/O)** | [leiserson_saxe_retime.py](../optimizer/leiserson_saxe_retime.py) | Initial `4.0 ns` (`250 MHz`) → **`2.0 ns` (`500 MHz`) FEASIBLE** (`IN[+0] → MUL[+1] → BORROW[+1] → OUT`, exact 2-cycle latency preserved!); **`1.5 ns` INFEASIBLE** |
