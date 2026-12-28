# Goal Round 7 — Boolean Algebra, Logic Synthesis & Formal Verification (100 Ideas -> Top 20)

1. Majority-Inverter Graph (`MIG`) depth reduction (`M(a,b,c) = ab+bc+ca`)
2. And-Inverter Graph (`AIG`) structural hashing (`Strash`)
3. Xor-And Graph (`XAG`) multiplicative-complexity minimization
4. Reduced Ordered `BDD` (`ROBDD`) canonical equivalence checking
5. Zero-suppressed `BDD` (`ZDD`) sparse Boolean function encoding
6. `ESOP` (Exclusive-Sum-of-Products) compact parity/popcount synthesis
7. `Shannon` cofactor expansion $f = x f_x + \bar{x} f_{\bar{x}}$ for `LUT6`
8. `Boole-Shannon` decomposition for wide multiplexers
9. `Ashenhurst-Curtis` functional decomposition into `LUT6` networks
10. `Satisfiability Don't-Cares (SDC)` pruning unreachable activation states
11. `Observability Don't-Cares (ODC)` ignoring masked outputs
12. `Espresso` heuristic two-level SOP minimization
13. `Quine-McCluskey` exact prime implicant extraction
14. `Reed-Muller` / Algebraic Normal Form (`ANF`) exact polynomial over `GF(2)`
15. `Walsh-Hadamard` spectral Boolean classification (`LUT6` symmetry!)
16. `Symmetric Boolean` function collapse (`popcount` = 1 `LUT6`!)
17. `Threshold gate` synthesis for BNN activation comparisons
18. `K-map` hazard-free cover eliminating dynamic glitch power
19. `E-graph` equality saturation (`egglog`) algebraic rewrites
20. `AC-rewriting` (associativity/commutativity) exposing shared factors
21. `Distributivity` factoring $ab + ac \to a(b+c)$ saving `DSP48E1`!
22. `Gröbner basis` $\bmod 2^w$ exact datapath verification
23. `Bitwuzla` SMT bit-vector equivalence proofs
24. `Z3` integer-linear layout synthesis (`DSP48E1` lane packing!)
25. `CaDiCaL` / `MiniSat` `SAT` miter equivalence checking
26. `Tseitin` transformation linear-size CNF encoding
27. `IC3` / `PDR` unbounded sequential safety proofs
28. `BMC` (Bounded Model Checking) $k$-cycle latency equivalence
29. `K-induction` inductive FSM invariant verification
30. `Craig interpolation` compact abstraction refinement
31. `AIG` rewriting (4-cut NPN canonical replacement)
32. `NPN` equivalence classes collapsing 65,536 4-input funcs to 222!
33. `LUT6_2` dual-output 5-input sharing extraction
34. `MUXF7` / `MUXF8` wide-mux carry-free tree folding
35. `CARRY4` propagate/generate (`P`/`G`) exact comparator folding
36. `De Morgan` push-down removing redundant inverters
37. `Constant propagation` folding frozen quantized weights
38. `Dead-code elimination` pruning unused MSB sign bits
39. `Common subexpression elimination (CSE)` across Conv kernels
40. `Strength reduction` replacing `x * 2^k` with wire shifts
41. `Shift-and-add` tree for small odd constants (`3, 5, 7, 9, 15`)
42. `Wallace` `3:2` compressor tree minimizing critical-path depth
43. `Dadda` minimal-counter multiplier reduction tree
44. `4:2` compressor cell mapping cleanly to dual `LUT6`s
45. `Ripple-carry` vs `Kogge-Stone` parallel-prefix adder tradeoff
46. `Brent-Kung` minimal-area parallel-prefix adder
47. `Carry-select` speculative adder hiding carry delay
48. `Carry-skip` bypass blocks for fast wide comparators
49. `One-hot` FSM encoding cutting next-state LUT depth to `1`!
50. `Gray-code` FSM state encoding minimizing transition glitches
51. `Retiming` across `LUT6` boundaries balancing pipeline stages
52. `Clock-gating` enable extraction (`CE` pin on `FDRE`)
53. `Operand isolation` freezing multiplier inputs when idle
54. `Glitch-free` registered output slicing on high-fanout nets
55. `Exact` `pop6` (`6→3`) synthesis in 3 `LUT6`s
56. `Exact` `pop5` (`5→3`) sharing via `LUT6_2`
57. `Exact` `<=6`-input comparator folding into 1 `LUT6`
58. `Exact` `2:1` mux tree absorption into `INIT` truth table
59. `Exact` `AND/OR/XOR` bubble-pushing into `LUT6` inputs
60. `Exact` `bit-blast` miter verification for custom Yosys passes
61. `Sequential` equivalence checking (`SEC`) for `MREG=0 → 1`
62. `Equivalence` checking of `DSP48E1` packing transforms
63. `Signed` vs `unsigned` range proof removing sign-extension bits
64. `Zero-bit` tracking eliminating constant-zero product lanes
65. `Equality` predicate collapsing `a == b` via `XNOR` + `AND` tree
66. `Inequality` `a < b` carry-out extraction
67. `Population` parity via single folded `LUT6` tree
68. `Priority encoder` synthesis via `x & -x` isolate-LSB
69. `Barrel shifter` logarithmic `log2(N)` mux stage decomposition
70. `Leading-zero` detector hierarchical `4-bit` nibbles
71. `CRC` parallel matrix-unrolled `GF(2)` XOR network
72. `Scrambler` self-synchronizing `LFSR` parallel advance matrix
73. `LFSR` jump-ahead (`M^k` over `GF(2)`) multi-cycle RNG seeding
74. `Boolean derivative` $\partial f / \partial x_i = f_{x_i} \oplus f_{\bar{x}_i}$ fault sensitivity!
75. `Majority` median-of-3 filter in 1 `LUT6` (noise rejection!)
76. `Threshold-2-of-5` voter in 1 `LUT6`
77. `Bitwise` `IMPLY` / `NAND` completeness reduction
78. `Polarity` assignment minimizing inverted wire count
79. `Pin-swapping` commutative `LUT6` inputs for zero-detour routing
80. `Duplicate` high-fanout inverters inside destination `LUT6` `INIT`
81. `Absorb` control-set resets into synchronous `INIT` where valid
82. `Merge` equivalent registers (`opt_merge`) across replicated layers
83. `Prevent` merging on `(* keep *)` fanout-cloned `qclone` regs
84. `Pack` `ROM` lookup tables into `LUT6` distributed memory
85. `Fold` constant-address muxes into single wire tie-offs
86. `Verify` `no combinational loops` via `SCC` before `nextpnr`
87. `Verify` `no latches` inferred on combinational `always @(*)`
88. `Formal` invariant checking on FIFO `full`/`empty` pointers
89. `Formal` AXI3 handshake protocol assertions (`VALID` stable!)
90. `Formal` CDC 2-FF reset-synchronizer structural check
91. `Truth-table` hashing deduplicating identical `LUT6` cells
92. `Cofactor` factoring separating shared high-fanout select bit
93. `Exact` `3-input` majority rewriting reducing `LUT` depth
94. `XOR` parity cancellation $x \oplus x = 0$ across reduction trees
95. `Idempotence` $x \land x = x$ / absorption $x \lor (x \land y) = x$
96. `Consensus` theorem $xy + \bar{x}z + yz = xy + \bar{x}z$
97. `Dual` network inversion swapping `AND↔OR` & `0↔1`
98. `Quantifier` elimination checking realizability of lane packing
99. `Bit-level` equivalence certificate export for reproducible CI
100. `Automated` fuzzing + SMT counterexample shrinking for RTL bugs

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round07_top20.py`
1. `[EXACT]` `MIG` majority axiom associativity/distributivity (Bitwuzla)
2. `[EXACT]` `ANF` / Reed-Muller transform exactness on `6`-input `LUT6`
3. `[EXACT]` `Shannon` cofactor decomposition on `LUT6` truth table
4. `[EXACT]` `De Morgan` push-down equivalence
5. `[EXACT]` `Consensus` theorem redundant-term elimination
6. `[EXACT]` `Absorption` law `x | (x & y) == x`
7. `[EXACT]` `Boolean derivative` sensitivity ($\partial f / \partial x_i$)
8. `[EXACT]` `Distributivity` `a*b + a*c == a*(b+c)` (Bitwuzla 16b!)
9. `[EXACT]` `Branchless abs` `(x ^ m) - m` (Bitwuzla 32b!)
10. `[EXACT]` `Isolate LSB` `x & -x` power-of-2 check (Bitwuzla!)
11. `[EXACT]` `SWAR` parallel 8-bit popcount equivalence (Bitwuzla!)
12. `[EXACT]` `GF(2)` `LFSR` jump-ahead matrix $M^k$ vs $k$ scalar steps
13. `[EXACT]` `Tseitin` `AND` gate CNF satisfiability equivalence
14. `[EXACT]` `Wallace` `3:2` full-adder identity `a+b+c == s + 2*cout`
15. `[EXACT]` `NPN` `LUT6` truth-table symmetry (`pop6` permutation invariance)
16. `[EXACT]` `Signed` range proof eliminating spurious upper bits
17. `[EXACT]` `XOR` self-cancellation parity reduction
18. `[EXACT]` `Strength reduction` `x * 9 == (x << 3) + x` (Bitwuzla!)
19. `[EXACT]` `Strength reduction` `x * 15 == (x << 4) - x` (Bitwuzla!)
20. `[EXACT]` `AXI` handshake stability invariant check
