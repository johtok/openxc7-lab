# Round 2 Top-10 Mathematical Tricks — 10/10 Implemented & Verified

All 10 Round-2 tricks implemented, verified, and benchmarked on real tools (`Yosys 0.52`, `iverilog 12.0`, `SymPy`, `NumPy`/`SciPy`).

| Rank | Trick | File | Verified Result |
| ---: | --- | --- | --- |
| **1** | **#57 Forman–Ricci curvature** | [ricci_curvature_bnn12k.py](../analysis/ricci_curvature_bnn12k.py) | `bnn12k` (`43,370` edges, `0.30s`): `min=-22`, `median=-8`; flags exact degree-`(12,14)` bridge edges |
| **2** | **#64 Huffman variable-arrival adder tree** | [huffman_adder_tree.py](../optimizer/huffman_adder_tree.py) | Linear `7.60 ns` → balanced `6.00 ns` → **Huffman `5.00 ns` (`−34.2%` vs linear, `−16.7%` vs balanced)** |
| **3** | **#91 Karatsuba `32×32` multiplier** | [ml_karatsuba_32x32.v](../benchmarks/ml/ml_karatsuba_32x32.v) | **`200/200` exact** (`0xFFFFFFFF^2`). Yosys: **`4 → 3 DSP48E1 (−25.0%)`** *(+51 LUT, +14 C4)* |
| **4** | **#62 Binary De Bruijn BIST sequences** | [debruijn_bist.py](../optimizer/debruijn_bist.py) | `B(2,4)=16/16`, `B(2,6)=64/64`, `B(2,8)=256/256` **100.0% unique window coverage** |
| **5** | **#73 Perron–Frobenius centrality** | [perron_frobenius_fanout.py](../analysis/perron_frobenius_fanout.py) | `bnn12k` (`19,720` cells, **`0.01s`**): `lambda_max=5.59`, ranks top fanout hubs (`cell 16450, 16452`) |
| **6** | **#38 Weibull 100-seed `Fmax` predictor** | [weibull_fmax_predict.py](../analysis/weibull_fmax_predict.py) | From 5 runs: `p01=111.78 MHz`, `p05=112.49`, `p50=115.14`, `p99=119.71 MHz` |
| **7** | **#1 Symbolic polynomial (Gröbner-style)** | [groebner_mod2w_verify.py](../tests/groebner_mod2w_verify.py) | **`4/4` EXACT zero-ideal proofs in `87.64 ms`** (`Karatsuba`, `Gauss cmul`, `Winograd F(2×2,3×3)`, `offset-binary`) |
| **8** | **#97 Parallel IEEE CRC-32 (`GF(2)` matrix)** | [crc32_parallel_check.py](../optimizer/crc32_parallel_check.py) | **`100/100` exact** vs `zlib.crc32` (`final=0xF3DE49AA`, `A=452/1024`, `B=452/1024`) |
| **9** | **#100 Sobol QMC vs pseudo-random** | [sobol_vs_random.py](../optimizer/sobol_vs_random.py) | `N=64, D=4`: **`16.14×` lower `L2` discrepancy**, **`−15.3%` smaller max blind spot** |
| **10** | **#39 Little's Law / M/M/1 FIFO sizer** | [fifo_queue_sizing.py](../analysis/fifo_queue_sizing.py) | `1× RAMB18E1` for `qnn_10x`/`u1_400mac` (`P_drop < 1e-6`); `1× RAMB36E1` for `bnn12k` burst |
