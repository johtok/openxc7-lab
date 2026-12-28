# Round 3 Top-10 Mathematical Tricks — 10/10 Implemented & Verified

All 10 Round-3 tricks implemented, verified, and benchmarked on real tools (`Yosys 0.52`, `iverilog 12.0`, `NumPy`/`SciPy`).

| Rank | Trick | File | Verified Result |
| ---: | --- | --- | --- |
| **1** | **#30 KL-divergence `UINT4` clipping** | [kl_clip_quant.py](../optimizer/kl_clip_quant.py) | Honest caveat: KL chose `T=5.49` (vs max-abs `21.96`), raising total MSE `0.1624 → 1.7252` because of the 1% large outliers (`12..22`) — calibrate KL vs MSE to the downstream task! |
| **2** | **#11 & #20 2-adic Hensel inverse + $v_2(x)$** | [hensel_2adic_inv.py](../optimizer/hensel_2adic_inv.py) | **`1,000/1,000` random odd 32-bit exact** (`a * inv ≡ 1 mod 2^32` in 5 steps); free wire-shift extraction (`80 = 5 << 4`) |
| **3** | **#44 Hopcroft FSM minimization** | [hopcroft_fsm_min.py](../optimizer/hopcroft_fsm_min.py) | `8 → 4` states (**`−33.3%` state FFs**, **`200/200` traces exact**) |
| **4** | **#28 Submodular greedy `(1 − 1/e)`** | [submodular_clone_select.py](../optimizer/submodular_clone_select.py) | Greedy covered `16/18` paths = **`100.0%` of global brute-force OPT** (theory `>= 63.2%`) |
| **5** | **#70 Tarjan single-wire bridges** | [tarjan_bridges_bnn12k.py](../analysis/tarjan_bridges_bnn12k.py) | `ebaz_gpio_bnn12k` (`19,720` cells, **`0.02s`**): **`103` single-wire bridges** |
| **6** | **#68 Topological depth histogram** | [topo_depth_report.py](../analysis/topo_depth_report.py) | Pre-P&R FF-to-FF depth: `bnn12k=9`, `u2_240mac=10`, `u1_400mac=12`, `kws=17`, `qnn_10x=37` |
| **7** | **#51 Goertzel single-bin DFT** | [ml_goertzel_tone.v](../benchmarks/ml/ml_goertzel_tone.v) | **`1 DSP48E1`**, `48 LUT`, `6 C4`, `48 FF`; **on-bin `8,192` vs off-bin `4` (`2,048×` SNR separation!)** |
| **8** | **#100 Dyadic rational scale finder** | [dyadic_scale_finder.py](../optimizer/dyadic_scale_finder.py) | `1/pi = 163/2^9` (`0.0155%`), `1/sqrt2 = 181/2^8` (`0.0107%`), `1/255 = 257/2^16` (`0.0015%`) |
| **9** | **#82 Conformal `Fmax` prediction band** | [conformal_fmax_ci.py](../analysis/conformal_fmax_ci.py) | **Pure-fabric (`n=2`): `±2.76 MHz`** vs **`DSP48E1 MREG=0` (`n=6`): `±287.83 MHz` (`104×` wider!)** |
| **10** | **#86 Bootstrapped 95% geomean CI** | [bootstrap_geomean_ci.py](../analysis/bootstrap_geomean_ci.py) | `DSP48E1`: **`0.375× (−62.5%)` `[0.265×, 0.535×]`**; `LUT`: **`0.812× (−18.8%)` `[0.684×, 0.963×]`**; time: **`0.165× (−83.5%)` `[0.134×, 0.239×]`** |
