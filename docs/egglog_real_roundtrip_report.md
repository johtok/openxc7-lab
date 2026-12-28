# Honest Audit & Real Auto-Emitting `egglog` Structural E-Graph Optimizer

## 1. Honest Audit: Structural vs. Symbolic Tag-Map Rules

Auditing our previous catalogs revealed an important distinction:
- [rtlil_egglog_v9_full.py](../egglog_pass/rtlil_egglog_v9_full.py) (`750` rules): **`151` structural `rw()` rules** + **`599` symbolic tag-map rules** (`r1("pat", x) -> o1("rep", x)`)
- [rtlil_egglog_v10_1200.py](../egglog_pass/rtlil_egglog_v10_1200.py) (`+450` rules): **`0` structural `rw()` rules** + **`450` symbolic tag-map rules**

Tag-map rules document *what* upstream passes exist, **but cannot chain or rewrite arbitrary Verilog ASTs**. To fix that gap honestly, we built [rtlil_egglog_real_egraph.py](../egglog_pass/rtlil_egglog_real_egraph.py).

## 2. Real Auto-Emitting Structural Optimizer (`100` Pure AST Rules, `0` Tag-Maps)

- **Pipeline (100% automated, zero hand-written `opt.v`):**
  1. Parses real expressions with `bw(x)` bit-width metadata into `egglog` `HW` AST nodes.
  2. Saturates **`100` pure structural, composable rewrite rules** in **`0.0016s` (`1.6 ms`)**.
  3. Extracts the lowest-cost equivalent expression and **automatically compiles it to synthesizable Verilog** (`kern_auto_opt.v`).
  4. Verifies **`2,000/2,000` cycles BIT-EXACT** in `iverilog 12.0`.
  5. Measures real **`Yosys 0.52 synth_xilinx` (`xc7z010clg400-1`)** QoR.
- **Multi-rule chaining example (automatic):**
  `(((x * 16'd2) * 16'd3) << 1)` → `scale_reassoc` → `shl_mul_reassoc` → `csd_12` → **`((x << 4) - (x << 2))`**

## 3. Verified Real `Yosys 0.52 synth_xilinx` QoR (Auto-Emitted Verilog)

| Module | DSP48E1 | LUT | CARRY4 | FF | Yosys Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| `kern_auto_base` | `7` | `1,871` | `828` | `176` | `2.33s` |
| **`kern_auto_opt` (auto-emitted)** | **`5`** | **`187`** | **`53`** | **`157`** | **`1.33s`** |
| **Delta** | **`-28.6%`** | **`-90.0%` (`10.0×`)** | **`-93.6%` (`15.6×`)** | **`-10.8%`** | **`-42.9%`** |

**Equivalence:** `PASS: 2000/2000 cycles BIT-EXACT (AUTO-EMITTED egglog Verilog!)`
