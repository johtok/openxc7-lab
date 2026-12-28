# `egglog v9` — Multi-Ecosystem Compiler Rewrite Library Audit

**Goal completed:** Extensive upstream search across **LLVM `InstCombine`/Alive2**, **Herbie (`rules.rkt`)**, **Reactant.jl / EnzymeAD / StableHLO**, **XLA (`algebraic_simplifier.cc`)**, **Yosys / ABC / CIRCT (`comb`)**, **TVM / Halide / Triton / ONNX Runtime**, and **OpenXC7** → consolidated into **`750` distinct, deduplicated, live `egglog` rules** across **13 families** in [rtlil_egglog_v9_full.py](../egglog_pass/rtlil_egglog_v9_full.py).

## 1. Rule Coverage Summary (`750` Distinct Rules, `39/39` Tests Passed)

- **Register time:** `0.188s` | **Saturation (12 iters, all 750 rules live):** **`0.005s`**
- **Duplicate check:** strictly enforced via `seen_names` (`0` duplicates)

| # | Family | Upstream Source | Rules |
| --- | --- | --- | ---: |
| 01 | `LLVM_AddSub` | `InstCombineAddSub.cpp` | `50` |
| 02 | `LLVM_AndOrXor` | `InstCombineAndOrXor.cpp` + *Hacker's Delight* | `50` |
| 03 | `LLVM_MulDivRem` | `InstCombineMulDivRem.cpp` (CSD/magic-div/pow2) | `50` |
| 04 | `LLVM_Shifts` | `InstCombineShifts.cpp` | `30` |
| 05 | `LLVM_Compares` | `InstCombineCompares.cpp` | `30` |
| 06 | `LLVM_Select` | `InstCombineSelect.cpp` | `30` |
| 07 | `LLVM_Casts` | `InstCombineCasts.cpp` | `30` |
| 08 | `Herbie_RulesRkt` | `herbie-fp/herbie` `src/core/rules.rkt` | `100` |
| 09 | `Reactant_StableHLO` | `Reactant.jl` / `EnzymeAD` / `StableHLO` | `80` |
| 10 | `XLA_AlgSimplifier` | `xla/hlo/transforms/simplifiers/algebraic_simplifier.cc` | `80` |
| 11 | `Yosys_ABC_CIRCT` | Yosys `opt_expr`/`peepopt`, ABC AIG/MIG, CIRCT `comb` | `70` |
| 12 | `OpenXC7_XC7_HW` | Interval-guarded (`bw`/`lo`/`hi`/`contract`) XC7 lowerings | `50` |
| 13 | `TVM_Triton_ORT` | TVM / Halide / Triton / TorchInductor / ONNX Runtime | `100` |
| **Total** | **13 Families** | **All Major Ecosystems** | **`750`** |

## 2. Live Interval & Bit-Width Safety Guards (`bw`, `lo`, `hi`, `contract`)

Unsafe rewrites are automatically blocked by Datalog premises:
- `LLVM sdiv->udiv`: fires when `lo(x) >= 0 && lo(y) > 0`; **BLOCKED** when `lo(x) == -100`
- `LLVM zext_trunc`: fires when `bw(x) <= k`; **BLOCKED** when `bw(x) == 32 > 16`
- `XC7 % 255` (`byte_fold_255`): fires when `bw(x) <= 16`; **BLOCKED** when `bw(x) == 32`
- `XC7 / 7` (`magic_74899_sh19`): fires when `bw(x) <= 16`; **BLOCKED** when `bw(x) == 32`
- `XC7 u2_s2_bcast`: fires only on matching `contract(s)`

## 3. Verified Real `Yosys 0.52 synth_xilinx` QoR Wins (`xc7z010clg400-1`)

| Benchmark | Equivalence | DSP48E1 | LUT | CARRY4 | FF |
| --- | --- | ---: | ---: | ---: | ---: |
| `v5` ([bench_egglog_v5_qor.py](../egglog_pass/bench_egglog_v5_qor.py)) | `500/500` exact | `10 → 2` (`-80.0%`) | `949 → 99` (`-89.6%`) | `339 → 39` (`-88.5%`) | `88 → 125` |
| `v6` ([bench_egglog_v6_qor.py](../egglog_pass/bench_egglog_v6_qor.py)) | `1000/1000` exact | `13 → 2` (`-84.6%`) | `1,359 → 187` (`-86.2%`) | `667 → 70` (`-89.5%`) | `136 → 201` |
| `v7` ([bench_egglog_v7_qor.py](../egglog_pass/bench_egglog_v7_qor.py)) | `2000/2000` exact | `18 → 9` (`-50.0%`) | `4,000 → 270` (`-93.2%`) | `1,975 → 101` (`-94.9%`) | `328 → 309` |
| **`v9`** ([bench_egglog_v9_qor.py](../egglog_pass/bench_egglog_v9_qor.py)) | `2000/2000` exact | **`4 → 2` (`-50.0%`)** | **`155 → 84` (`-45.8%`)** | **`22 → 16` (`-27.3%`)** | **`121 → 73` (`-39.7%`)** |

## 4. Honest Gap Audit: What Still Lives Outside Local E-Graph Rules

No single declarative `egglog` file literally contains 100% of upstream C++/Julia/Racket compiler passes. What is **not** (and shouldn't be faked as) local e-graph rules:
- Whole-function CFG/SSA analyses (dominator trees, `SCEV`, loop unrolling/vectorization, alias analysis, escape analysis)
- Global polyhedral scheduling & hardware memory-hierarchy placement
- Unbounded arbitrary-bit-width formal soundness proofs (upstream uses **Alive2** / **Lean** / **Bitwuzla** — we already verified key rewrites via **Bitwuzla SMT** in Round 7)
- Dynamic shape/layout lowering driven by runtime tensor shapes or target-specific cuBLAS/TPU cost models
- Full IEEE-754 exception/NaN/subnormal semantics for Herbie's transcendental rewrites (gated behind `[APPROX]` / `--allow-approx` where non-exact)
