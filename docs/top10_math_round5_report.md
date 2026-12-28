# Round 5 Top-10 Mathematical Tricks — 10/10 Implemented & Verified

All 10 Round-5 tricks implemented, verified, and benchmarked on real OpenXC7 Lab data (`results/master_metrics.csv`, `ebaz_gpio_bnn12k`, `SymPy`, `NumPy`/`SciPy`).

| Rank | Trick | File | Verified Result |
| ---: | --- | --- | --- |
| **1** | **#56 2-SAT dual-polarity (`Tarjan SCC`)** | [twosat_polarity_pack.py](../optimizer/twosat_polarity_pack.py) | `8` lanes, `14` clauses → **SAT `[1,0,1,1,0,1,0,1]`** (100% verified) |
| **2** | **#82 LPT multi-core build scheduler** | [lpt_build_scheduler.py](../runner/lpt_build_scheduler.py) | 10 real builds (`sum=1,371s`): `3` workers FIFO `729.5s` → **LPT `497.0s` (`−31.9%`, exact OPT)** |
| **3** | **#83 Exact 0/1 Knapsack `DSP48E1` packer** | [knapsack_dsp_packer.py](../optimizer/knapsack_dsp_packer.py) | Packs **`79/80` DSP48E1** → **`223 GOP/s`** optimal subset |
| **4** | **#96/#97 Wilcoxon + BH-FDR** | [wilcoxon_fdr_qor.py](../analysis/wilcoxon_fdr_qor.py) | `DSP48E1`: `W=21.0, p=0.01562`; `LUT/LC`: `W=21.0, p=0.01562` — **both BH-FDR `SIGNIFICANT`** |
| **5** | **#98 Bland–Altman (`n=9` live shells)** | [bland_altman_sta.py](../analysis/bland_altman_sta.py) | **Pure-fabric (`n=2`): bias `+2.45 MHz`, SD `0.44 MHz`** vs **`DSP>0` (`n=7`): bias `+45.04`, SD `200.88 MHz` (`456×`!)** |
| **6** | **#64 XC7Z010 site-percolation curve** | [percolation_routing_curve.py](../analysis/percolation_routing_curve.py) | Sharp phase transition at **`~41%` occupancy** (`93.7% → 29.8% → 7.9%`); at `92.9%` free sites shatter into **`1,083` islands (`0.3%`)** |
| **7** | **#5 Smith Normal Form (`SNF`)** | [snf_bram_banking.py](../optimizer/snf_bram_banking.py) | Exact diagonal `[[2,0,0],[0,6,0],[0,0,12]]` (`2 | 6 | 12` invariant factors) |
| **8** | **#85 `2-opt` TSP scan-chain ordering** | [tsp_2opt_scanchain.py](../optimizer/tsp_2opt_scanchain.py) | `80` DSP48E1 taps: `5,908.8 → 367.2` tile-units (**`−93.8%` wirelength**) |
| **9** | **#75 Abramowitz–Stegun rational `GELU`** | [as_gelu_rational.py](../optimizer/as_gelu_rational.py) | Zero-ROM **`RMSE = 1.086e-07`** (`max_err = 2.111e-07`, **`808,889×`** lower than ReLU) |
| **10** | **#69 Moran's *I* spatial autocorrelation** | [moran_i_spatial.py](../analysis/moran_i_spatial.py) | `bnn12k` (`19,720` cells): **`I = −0.2051`** (strongly dispersed / bipartite degree pattern) |
