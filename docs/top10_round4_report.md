# Round 4 Top-10 Execution Report

| # | Deliverable | Verified Result |
| ---: | --- | --- |
| **1** | [bram_stream_harness.v](../hardware/wrapper/bram_stream_harness.v) (`$clog2(DEPTH)`) | **`DEPTH=1024`: `RAMB36E1 = 1` (`0 DRAM`)**; **`DEPTH=2048`: `RAMB36E1 = 2` (`0 DRAM`)** |
| **2** | [bitwuzla_pop_csa_proof.py](../tests/bitwuzla_pop_csa_proof.py) | **`4/4` `Bitwuzla` `QF_BV` proofs `UNSAT` in `5.78 ms`** (`pop4`, `pop5`, `pop6`, `LUT6_2 3:2 CSA`) |
| **3** | [ebaz_gpio_kws.v](../hardware/wrapper/ebaz_gpio_kws.v) (`ml_kws_conv1d`) | Compiled in **`8.8s`** (`572 LUT`, `109 FF`, `0 DSP`, `5 C4`, `STA=102.76 MHz`). **`0xF8308A93 === 0xF8308A90` live**, **`SLCR`-verified PASS `100.00 MHz`** (cliff `133.33 MHz`, **`2.7%` STA match!**) |
| **4** | Fine-grained `u1_400mac` live shmoo (`80/80 DSP48E1`) | Exact cliff nailed: **`160.00 MHz` PASS (`128.0 GOP/s`, `0xEF258083`)** vs **`177.78 MHz` FAIL (`0xEF2D8043`)** |
| **5** | [export_master_metrics.py](../analysis/export_master_metrics.py) | Exported **`16` shells** → `results/master_metrics.csv` & `results/master_metrics.sqlite` |
| **6** | [Makefile](../Makefile) | One-command shortcuts: `make doctor`, `paths`, `audit`, `dashboard`, `metrics`, `formal`, `egglog`, `spectral` |
