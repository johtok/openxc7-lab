# QONNX Integration & Deep Dive: SAT Solvers, `egglog` v2, and `Rattle`

## 1. `QONNX` Frontend Verified (`fastmachinelearning/qonnx`)
- Implemented [qonnx_frontend.py](../onnx_qnn/qonnx_frontend.py) using `qonnx.core.modelwrapper.ModelWrapper`, `DataType`, and `cleanup_model` — the same quantized IR shared by **Brevitas**, **Xilinx FINN**, and **`hls4ml`**.
- Exported [qnn_digits_qonnx.onnx](../onnx_qnn/qnn_digits_qonnx.onnx) (`5,878` bytes, `UINT2` activations / `INT2` weights).
- Automatic planner output **matches our live silicon `ebaz_gpio_qnn_dsp` bitstream exactly**:
  - `MatMul_0` (`64 → 15`, `UINT2 × INT2`): **`5 packed DSP48E1`** (`pack3_offset_u2_bcast`, saves `10 DSPs`)
  - `MatMul_1` (`15 → 10`, `UINT2 × INT2`): **`3 packed DSP48E1 + 1 leftover`** (saves `6 DSPs`)
  - Total: **`25 MACs → 8 packed DSP48E1`** (budget: `80 DSP48E1`).

---

## 2. Upgraded `egglog` v2 — Contract-Guarded & DAG-Aware
- Implemented [rtlil_egglog_v2.py](../egglog_pass/rtlil_egglog_v2.py), applying insights from **SkyEgg** (`arXiv:2511.15323`) and **Churchroad** (`arXiv:2411.11036`):
  - **Functional/relational contract guards** (`contract(s)`, `max_t(s)`) inside the e-graph fixpoint engine ensure packing rules fire *only* when mathematically legal.
  - **Verified live (4/4 PASS):**
    - `u2_u2 (T=64 <= 113)` → `pack3_u2_zero_corr`
    - `u2_s2_bcast (T=64 <= 113)` → `pack3_offset_u2_bcast(..., shared_sum_x(cur_pix))`
    - `u4_tern (T=32 <= 34)` → `pack3_u4xtern_borrow`
    - `u4_tern_OVERFLOW (T=64 > 34)` → **`mac3_raw`** (safely refused!)

### Next High-ROI `egglog` Improvements
1. **True DAG / MILP extraction (like `SkyEgg` / `extraction-gym`):** greedy AST extraction double-counts shared subexpressions (`sum_x` across multiple `DSP48E1` groups, or pre-adders feeding multiple consumers). Using an **ILP/MILP extractor** (e.g., `scipy.optimize.milp` / HiGHS or CBC — zero commercial license!) finds the globally optimal shared DAG under hard `DSP <= 80, CARRY4 <= budget` limits.
2. **Chain `EqMap` (`cornell-zhang/eqmap`) post-Yosys:** let `egglog` + `xilinx_dsp_pack` handle **word-level DSP arithmetic**, then pass LUT-heavy regions (`lb_koios_red`, `lb_epfl_bar`) through `EqMap` for LUT-level e-graph remapping.
3. **E-graph bit-width lattice propagation:** infer `max_t` and `[min, max]` interval bounds directly from RTLIL counter/reset FSMs instead of passing `-max-accum` manually.

---

## 3. Can SAT Solvers Help Beyond Our Existing Z3 Proofs?
**Yes — specifically in 3 high-value niches (and NOT for full-chip P&R):**

| Problem | Right Solver | Why It Helps |
| --- | --- | --- |
| **Exact `DSP48E1` micro-packing / bit-placement discovery** | **Z3 / Bitwuzla** (QF_BV SMT) | Discover *new* exact lane layouts `(offset, shift, mask, borrow)` automatically for mixed widths (e.g., `INT3 × UINT5`, `UINT4 × INT3`) — like `Lakeroad` (`arXiv:2401.16526`) but multi-MAC! |
| **Exact `LUT6_2` dual-output superoptimization** | **CaDiCaL / Kissat / ABC** (CDCL SAT) | Pack pairs of 5-input functions sharing inputs into Xilinx `LUT6_2` (2 outputs in 1 physical LUT site) — exact SAT excels at tiny `<= 6`-input truth tables! |
| **Global lane-grouping & DAG extraction** | **HiGHS / CBC (MILP)** or **MaxSAT** | Choose *which* `2`- or `3`-MAC groups to pack together across a whole layer when operands are shared across overlapping subsets (generalized matching/packing with `sum_x` sharing!). |
| **Formal equivalence checking** | **Bitwuzla / Z3 / EQY** | Prove packed netlists match behavioral RTL. (Note: **`Bitwuzla`** is typically 5–20× faster than Z3 on pure `QF_BV` multiplier bit-vectors!) |
| *Whole-chip placement & routing* | *No (keep `nextpnr`)* | Too large for pure SAT; keep analytical/SA/heuristic P&R. |

**Concrete next experiment:** swap `z3` → `bitwuzla` (or benchmark both) for `8×8`/`16×16` proofs, and use **HiGHS (`scipy.optimize.milp`)** for global `egglog` DAG extraction!

---

## 4. Can `Rattle` Help?
Important distinction between **two** tools sharing that name:
1. **Anthropic's `Rattle`** (Rust-inspired formally verified language with dependent types & `requires`/`ensures` contracts checked to x86 machine code):
   - **Verdict:** **Not for FPGA synthesis/DSP passes** (targets CPU machine code, not Verilog/RTLIL/`DSP48E1`; our Z3 `QF_BV` proofs + `iverilog` + live silicon BIST are the right verification stack for hardware passes).
   - **Where it *could* help later:** writing a formally verified host-side loader / signature checker (`bit2bin`, checksum verifier, or `ebaz` protocol client) with zero memory/arithmetic bugs — nice-to-have, low immediate ROI compared to `QONNX` + `MILP` + `Bitwuzla`.
2. **Prefix.dev's `Rattler` / `pixi`** (fast Rust-based Conda/conda-forge environment & lockfile manager):
   - **Verdict:** **Useful for reproducible lab packaging** (already mentioned as `pixi.toml` in the original handoff!), especially when sharing `openxc7-lab` so collaborators get exact pinned Python/`qonnx`/`egglog`/`z3`/`iverilog` versions across Linux distros alongside our Podman images.

---

## 5. Implemented & Verified Upgrades
1. **HiGHS MILP Whole-Chip DAG Extractor ([milp_dag_extract.py](../egglog_pass/milp_dag_extract.py)):**
   - Solves exact whole-design extraction under hard `DSP48E1 <= 80` and `CARRY4` budgets, charging shared `sum_x` registers **once per layer**.
   - `qnn_digits.onnx` (`25` MACs): selects `baseline_dsp` (`25/80 DSP, 0 C4, 200 LUT`).
   - 3-layer `208`-MAC QNN (impossible unpacked): fits exact **`80/80 DSP48E1`** (`pack2_u4xs4` `32` + `pack3_offset_bcast` `32` w/ 1 shared `sum_x` + `pack3_u4xtern` `16`, `355 CARRY4`, `3,072 LUT`).
2. **Automatic Z3 `DSP48E1` Lane-Layout Synthesizer ([synthesize_dsp_layout.py](../optimizer/synthesize_dsp_layout.py)):**
   - Discovered & formally proved **`21/21` exact unsigned `DSP48E1` layouts** in `<0.7s` total:
     - `UINT1 × UINT1`: **`5` lanes, `k=5`, `T_max=31` → `400 MAC/cycle` on XC7Z010**
     - `UINT2 × UINT2`: **`3` lanes, `k=11`, `T_max=227`** (`2×` longer than `k=10`!)
     - `UINT4 × UINT4`: **`2` lanes, `k=20`, `T_max=4,660`** (`8×` longer than `k=17`!)
     - `UINT6 × UINT6`: **`2` lanes, `k=18`, `T_max=66` → `160 MAC/cycle`**
3. **SMT Solver Benchmark ([bench_smt_solvers.py](../tests/bench_smt_solvers.py)):**
   - `pack2_8s` (`UNSAT`): **`Bitwuzla` `9,361.8 ms`** vs **`Z3` `12,559.4 ms`** (**`1.34×` faster**).
4. **Reproducible Environment ([pixi.toml](../pixi.toml)):**
   - Prefix.dev `rattler`/`pixi` manifest pinning Python 3.11, `numpy`, `scipy`, `onnx`, `scikit-learn`, `z3-solver`, `egglog`, and `qonnx` with turnkey tasks.
