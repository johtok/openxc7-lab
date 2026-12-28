# Horizon 2 — Multi-Recipe Yosys/ABC9 Autotuning Report

Suite: 6 pinned `logikbench` (`58539b81d9c6`) designs × 5 Yosys `0.52` `synth_xilinx` recipes.

| Benchmark | Split | `default` LUT | Best Recipe | Best LUT | Delta | DSP | CARRY4 |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |
| `lb_gelu` | train | 127 | `abc9` | **43** | -66.1% | 3 | 13 |
| `lb_dotprod` | train | 0 | `default` | **0** | 0→0 (DSP) | 8 | 0 |
| `lb_firfix` | train | 0 | `default` | **0** | 0→0 (DSP) | 16 | 0 |
| `lb_epfl_bar` | train | 512 | `default` | **512** | +0.0% | 0 | 0 |
| `lb_koios_red` | held_out | 10351 | `abc9` | **7404** | -28.5% | 0 | 1032 |
| `lb_picorv32` | held_out | 2113 | `flatten_abc9` | **2087** | -1.2% | 4 | 143 |

- **Geometric-mean LUT ratio (4 LUT-bearing designs, oracle vs `default`):** **`0.699×` (`-30.1%`)**
- **Geometric-mean LUT ratio (2 held-out designs, oracle vs `default`):** **`0.841×` (`-15.9%`)**
- Notice that no single static recipe wins everywhere — motivating circuit-feature-conditioned selection (`default` wins `lb_epfl_bar`, `abc9`-family wins arithmetic/reduction layers).
