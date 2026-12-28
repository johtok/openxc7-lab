# Round 7 Top-10 Mathematical Tricks — 10/10 Implemented & Verified

All 10 Round-7 tricks implemented, verified, and benchmarked on real tools (`Yosys 0.52`, `iverilog 12.0`, `NumPy`/`SciPy`, and live `EBAZ4205` silicon).

| Rank | Trick | File | Verified Result |
| ---: | --- | --- | --- |
| **1** | **#63 Pairwise (`t=2`) covering array** | [pairwise_covering_array.py](../optimizer/pairwise_covering_array.py) | `8` flags: **`256 → 8` builds (`32.0×` fewer)**, **`112/112` (100.0%)** pairwise coverage |
| **2** | **#81 Fast Walsh–Hadamard (`FWHT8`)** | [ml_fwht8.v](../benchmarks/ml/ml_fwht8.v) | **`0 DSP48E1`**, `216 LUT2`, `72 C4`; **`100/100` exact involution (`FWHT^2 = 8x`)** |
| **3** | **#11 Bus-invert coding (`32b`)** | [bus_invert_coding.py](../optimizer/bus_invert_coding.py) | `5,000` words lossless: **`−10.7%` avg, `−39.3%` peak toggles** (`28 → 17` max) |
| **4** | **#93 SSTA Clark's analytic max** | [ssta_clark_max.py](../analysis/ssta_clark_max.py) | Analytic **`8.0148 ns`** vs `100k` MC `8.0166 ns` (**`0.0018 ns` delta**) |
| **5** | **#2 Zhou direct hypergraph Laplacian** | [zhou_hypergraph_lap.py](../analysis/zhou_hypergraph_lap.py) | `bnn12k` (`19,720` cells, `27,399` hyperedges, **`0.78s`**) matrix-free `eigsh` |
| **6** | **#42 Live binary-search `FCLK0` finder** | [binary_search_fmax.py](../runner/binary_search_fmax.py) | Live `ebaz` (`u1_400mac_mreg1`): found **`160.00 MHz` in `4/11` probes (`2.75×` faster)** |
| **7** | **#97 CDC synchronizer MTBF** | [cdc_mtbf_calc.py](../analysis/cdc_mtbf_calc.py) | At `160 MHz`: `1`-FF `3.17e-13 yrs` → **`2`-FF `5.30e+29 yrs`** |
| **8** | **#91 Elmore RC high-fanout delay** | [elmore_rc_delay.py](../analysis/elmore_rc_delay.py) | `4`-way cloned tree: **`8.67×` faster at `fanout=128`** (`11.09×` at `256`) |
| **9** | **#82 1D Fast Haar Wavelet** | [haar_wavelet_kws.py](../optimizer/haar_wavelet_kws.py) | Lossless **`2.220e-16`**, **`99.91%` energy** in `2×` smaller low-freq vector |
| **10** | **#31 CA Rule 30 chaotic BIST** | [ml_ca_rule30_bist.v](../benchmarks/ml/ml_ca_rule30_bist.v) | **`32 LUT3` (`1` LUT3/bit!), `32 FF`, `0 DSP48E1`**; **`50/50` exact** |
