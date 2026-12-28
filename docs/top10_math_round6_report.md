# Round 6 Top-10 Mathematical Tricks — 10/10 Implemented & Verified

All 10 Round-6 tricks implemented, verified, and benchmarked on real tools (`Yosys 0.52`, `iverilog 12.0`, `NumPy`).

| Rank | Trick | File | Verified Result |
| ---: | --- | --- | --- |
| **1** | **#51/#58 Max-plus tropical & Karp cycle mean** | [tropical_cycle_mean.py](../optimizer/tropical_cycle_mean.py) | 3-hop path `4.50 ns`; **MCM = `1.50 ns/stage` → ceiling `666.7 MHz`** |
| **2** | **#82 Lloyd–Max non-uniform `4`-bit quantizer** | [lloyd_max_quant.py](../optimizer/lloyd_max_quant.py) | Gaussian `N=10,000`: uniform RMSE `0.13550` → **`0.09840` (`1.38×` lower, same 4 bits)** |
| **3** | **#17 Latin-square conflict-free BRAM banks** | [latin_square_bram.py](../optimizer/latin_square_bram.py) | `8×8` tile / `8` banks: **`0/64` row conflicts, `0/64` col conflicts** |
| **4** | **#85 Audio `µ-law` companding (`16→8`b)** | [mulaw_audio_kws.py](../optimizer/mulaw_audio_kws.py) | Quiet speech SNR: `16.30 dB` → **`36.33 dB` (`+20.0 dB`!)** |
| **5** | **#91 Sweep-line peak concurrent `DSP48E1`** | [sweepline_resource_peak.py](../optimizer/sweepline_resource_peak.py) | Sum `138` DSPs → **peak `96` at `t=75`** (flags `80`-DSP overflow!) |
| **6** | **#43 Weighted Jaccard netlist similarity** | [minhash_netlist_sim.py](../analysis/minhash_netlist_sim.py) | Real `top.json`: `u1↔u1_mreg1` **`0.999`**, `qnn_4x↔qnn_10x` **`0.967`**, `bnn12k` outlier **`0.078`** |
| **7** | **#63 Xorshift32 BIST PRNG** | [ml_xorshift32_bist.v](../benchmarks/ml/ml_xorshift32_bist.v) | **`100/100` exact** (`0x085F55A8`); Yosys: **`34 LUT, 32 FF, 0 DSP48E1`** |
| **8** | **#94 Quadtree critical-path density** | [quadtree_congestion.py](../analysis/quadtree_congestion.py) | `bnn12k` (`14` endpoints): **`50.0%` in `ES/ES`**, `28.6%` in `EN/EN`, `21.4%` in `EN/WS` |
| **9** | **#71 Low-rank / Tensor-Train compression** | [tensor_train_compress.py](../optimizer/tensor_train_compress.py) | `64×64` QNN (`4,096` params): **`rank=6` → `768` (`5.33×` smaller, `3.34%` error)** |
| **10** | **#23 Savitzky–Golay integer FIR** | [savgol_integer_fir.py](../optimizer/savgol_integer_fir.py) | Honest result: on white-noise sinusoid, MA-5 RMSE `0.1236` beat SG-5 `0.1871` (`0.2564` raw) — SG preserves sharp peaks best at higher SNR |
