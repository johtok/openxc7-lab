# `egglog real v2` — `188` Pure Structural AST Rules + Auto-Emitted Verilog

**Zero symbolic tag-maps.** Every rule in [rtlil_egglog_real_v2.py](../egglog_pass/rtlil_egglog_real_v2.py) is an executable, composable AST rewrite drawn from **ROVER (Imperial/Intel)**, **E-Syn**, **CIRCT `comb`**, **LLVM `InstCombine`**, and ***Hacker's Delight* Ch. 2–4**.

- **Pure structural rules:** **`188`** (`0` tag-maps!)
- **Saturation time:** **`0.0033s` (`3.3 ms`)** over 12 iterations
- **Automatic Verilog emission:** `kern_rv2_base.v` & `kern_rv2_opt.v` both generated straight from `egglog` (zero hand-written `opt.v`)
- **Equivalence:** **`PASS: 2,000/2,000 cycles BIT-EXACT`** in `iverilog 12.0`

## Verified `Yosys 0.52 synth_xilinx` QoR (`xc7z010clg400-1`)

| Module | DSP48E1 | LUT | CARRY4 | FF | Yosys Time |
| --- | ---: | ---: | ---: | ---: | ---: |
| `kern_rv2_base` | `8` | `3,152` | `1,480` | `256` | `3.32s` |
| **`kern_rv2_opt` (auto-emitted)** | **`7`** | **`286`** | **`65`** | **`233`** | **`1.41s`** |
| **Delta** | **`-12.5%`** | **`-90.9%` (`11.0×`)** | **`-95.6%` (`22.8×`)** | **`-9.0%`** | **`-57.5%` (`2.35×` faster)** |

## Rule Sources Integrated (All `188` Structural Rules)

1. **Ring, constant folding & reassociation** (`ROVER` + `LLVM AddSub`): `39` rules
2. **Extended CSD / MCM strength reduction (`0 DSP`):** `45` constants (`2..257`)
3. **Algebraic factoring & DSP killers (`ROVER`):** `7` rules (`fac_add/sub`, `3→1 DSP`, `diffsq 2→1 DSP`)
4. **Boolean, AIG & MIG algebra (`E-Syn`):** `39` rules (including `maj3` laws, combining, absorption, De Morgan, consensus)
5. **Cross-domain arithmetic ↔ bitwise (*Hacker's Delight* Ch. 2):** `14` rules (`(x^y) - 2(~x&y) → x-y`, `(x^y)+(x&y) → x|y`, `(x|y)-y → x&~y`, etc.)
6. **Mux & lattice canonicalizers (`CIRCT comb`):** `16` rules (hoisting `add/sub/mul/and/or/xor` out of `sel`, nested same-cond `sel`, `min2`/`max2`)
7. **Exact power-of-2 `udiv`/`urem`:** `16` rules (`2..256`)
8. **Interval-guarded exact 16-bit folds & magic division (`bw(x) <= 16`):** `12` rules (`% {8191,257,127,255,63,17,15,3}`, `/ {3,5,7,10}`)
