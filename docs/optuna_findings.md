# Multi-Objective Optuna Synthesis Tuning Findings

Executed [optuna_synth_tune.py](../optimizer/optuna_synth_tune.py) (`TPESampler(multivariate=True)`, 20 trials per workload, minimizing `(LUT, CARRY4, synth_time)`):

| Workload | Baseline (`default`) | Best Static Recipe (5-recipe sweep) | Best Optuna Trial (20 trials) | Result |
| --- | ---: | ---: | ---: | --- |
| `lb_koios_red` | `10,351 LUT`, `1,160 C4` | **`7,404 LUT` (`-28.5%`), `1,032 C4`** (`abc9`) | `7,405 LUT` (`-28.5%`), `1,032 C4` (`share + abc9`) | Saturated exact Yosys/ABC9 ceiling |
| `lb_epfl_bar` | **`512 LUT`, `0 C4`** | **`512 LUT` (`+0.0%`), `0 C4`** (`default`) | `512 LUT` (`+0.0%`), `0 C4` (`opt_fast, abc9=False`) | Correctly avoided `-abc9` regression |

## Key Research Takeaway
1. **Optuna validates the flag ceiling:** 40 Bayesian trials over Yosys/ABC9 flags quickly converge to the exact same Pareto floor as our 5-recipe sweep (`7,404` vs `7,405 LUT` on `lb_koios_red`, `512` on `lb_epfl_bar`).
2. **Where the real `2×–10×` wins live:** structural compiler passes like our Z3-proven [xilinx_dsp_pack.cc](../patches/yosys/xilinx_dsp_pack.cc) (`7,391 → 916 LUT`, **`-87.6%`**, `800 → 0 CARRY4` on `400 MAC/cycle`) and equality saturation (`egglog` + HiGHS MILP) break through the ceiling that flag tuning alone cannot cross.
3. **Methodology catch:** failed `-nomux` trials (`0.3s` fast exit) must be pruned before Pareto extraction rather than given `(999999, 999999, dt)`.
