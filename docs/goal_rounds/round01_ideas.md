# Goal Round 1 — Number Theory, Modular Rings & Carry-Free Arithmetic (100 Ideas -> Top 20)

1. RNS `{251, 253, 255}` exact carry-free multiply-accumulate
2. Mersenne prime $2^{13}-1 = 8191$ modular reduction via bit-shift+add
3. Pseudo-Mersenne $2^{16}-1 = 65535$ end-around carry folding
4. Fermat number $2^8+1 = 257$ negate-and-fold reduction
5. Solinas generalized Mersenne prime reduction (`p = 2^17 - 2^3 - 1`)
6. Mixed-Radix Conversion (`MRC`) for RNS sign detection without big CRT
7. Barrett reduction using precomputed reciprocal $\lfloor 2^k / m \rfloor$
8. Montgomery modular multiplication (division-free odd-modulus reduction)
9. Exact `NTT` (`p = 12289`) for cyclic 1D convolution with zero rounding
10. Negacyclic `NTT` modulo $x^N + 1$ eliminating zero-padding overhead
11. `GF(2^4)` tower-field multiplication inside 1 `LUT6`
12. `GF(2^8)` composite field `GF(((2^2)^2)^2)` compact S-box/mul
13. Carry-less multiplication (`CLMUL` over `GF(2)[x]`) for hash/CRC/BNN
14. Chinese Remainder Theorem (`CRT`) precomputed Garner's mixed-radix weights
15. Base-3 ternary packing (`5` trits in `8` bits: $3^5 = 243 \le 256$)
16. Balanced ternary `{-1, 0, +1}` base-9 (`2` trits/digit) add-sub MAC
17. Redundant signed-digit (`BSD`) radix-2 carry-free accumulation
18. Radix-4 Booth recoding cutting partial products by `2×`
19. Radix-8 Booth recoding with precomputed `3x` hard multiple
20. Canonical Signed Digit (`CSD`) minimal-Hamming constant multipliers
21. Non-adjacent form (`NAF`) weight encoding (`33%` nonzero density)
22. Double-base number system (`2^a 3^b`) sparse multiplier encoding
23. Continued-fraction rational approximation of irrational constants (`π`, `e`, `√2`)
24. Farey sequence / Stern-Brocot optimal fixed-point rational scaling
25. `p`-adic lifting (Hensel's lemma) for exact modular multiplicative inverse
26. Extended Euclidean algorithm constant inverse table generation
27. Quadratic-residue (`QR`) index tables turning mod-$p$ mul into mod-$(p-1)$ add
28. Primitive-root discrete-log (`Zech's logarithm`) for `GF(p)` MACs
29. Fermat's Little Theorem inverse $a^{p-2} \bmod p$ via square-and-multiply
30. Karatsuba 2-way integer multiply (`4 → 3` sub-multiplies)
31. Toom-Cook 3-way multiply (`9 → 5` sub-multiplies)
32. Toom-Cook 4-way multiply (`16 → 7` sub-multiplies)
33. Schonhage-Strassen cyclic convolution for giant multi-word weights
34. Rader's prime-length `NTT` via generator permutation
35. Good-Thomas Prime-Factor Algorithm (`PFA`) eliminating twiddle factors
36. Winograd small-convolution algorithm over $\mathbb{Z}/p\mathbb{Z}$
37. `mod 2^w` wrapping exactness eliminating overflow guards on linear rings
38. Unsigned bias-offset lifting for signed `INT` inside unsigned `DSP48E1`
39. Two's-complement negation fusion (`-a` folded into `SUB` `ALUMODE`)
40. Exact integer division by constant via Granlund-Montgomery magic multiplier
41. Exact divisibility test mod `3, 5, 7, 15` via periodic digit folding
42. LFSR maximal-length Galois field PRNG (`x^32 + x^22 + x^2 + x + 1`)
43. Xorshift32 / Xoshiro128++ fast hardware RNG for stochastic rounding
44. Weyl-sequence low-discrepancy quasi-random generator (`x + α mod 1`)
45. Golden-ratio R1 quasi-random sequence for lower-variance SR than LFSR
46. Van der Corput bit-reversal sequence (literally wire permutation, 0 LUTs!)
47. Sobol direction-number sequence for quasi-Monte-Carlo `MeZO`
48. Checksum-mod-255 (`Adler`/`Fletcher`) inline error detection per tile
49. Hamming `(7,4)` / SECDED parity protection for overclocked `BRAM`
50. BCH/CRC-16 polynomial signature over `S_AXI_HP0` DMA streams
51. Exact bit-width interval arithmetic tightening accumulator widths
52. Affine arithmetic correlation tracking reducing interval pessimism
53. Modulo-scheduling loop pipeling (initiation interval `II=1`)
54. Co-prime bank-modulus addressing (`addr mod 7`) for conflict-free BRAM
55. Skewed latin-square matrix storage for simultaneous row/col reads
56. Prime-stride permutation interleaving eliminating DDR3 bank conflicts
57. Modular hash table (`h(x) = (a·x) >> (32-k)`) Fibonacci hashing
58. Multiplicative inverse `mod 2^k` via Newton's `x = x(2 - a·x)`
59. Exact reciprocal `1/d` via Goldschmidt iteration
60. Square-root integer floor via digit-by-digit non-restoring shift-sub
61. Binary GCD (`Stein's algorithm`) shift-only GCD for ratio reduction
62. Exact rational quantization `n/d` eliminating power-of-2 scale loss
63. Zeckendorf Fibonacci representation (no adjacent `1`s, sparse adds!)
64. Negabinary (`base -2`) representation (sign-free addition/subtraction!)
65. Complex-base (`-1 + j`) single-register Gaussian integer MAC
66. Eisenstein integer (`ω = e^{2πi/3}`) packing for hexagonal Conv grids
67. Quaternionic integer (`Lipschitz`) 4D rotation packing
68. Split-complex / hyperbolic numbers for light-cone/Minkowski layers
69. Dual numbers (`a + bε, ε²=0`) exact forward-mode autodiff in hardware!
70. Hyperdual numbers (`ε₁ε₂`) exact Hessian-vector products in hardware!
71. Exact `mod 3` sum-of-bits popcount shortcut for ternary activations
72. Exact `mod 7` lookup for 3-bit residue checksum verification
73. Residue-coded fault-tolerant `DSP48E1` MAC (`3×` check mod 3)
74. Modular exponentiation lookup for small-exponent `E2M1` scales
75. Fixed-modulus cyclic shift accumulator replacing barrel shifter
76. Exact rounding-half-to-even via LSB+guard+sticky boolean predicate
77. Sticky-bit OR-reduction tree for exact IEEE rounding flags
78. Leading-zero count (`LZC`) via divide-and-conquer binary tree
79. Trailing-zero count (`TZC`) via `x & (-x)` isolate-LSB identity
80. Population count (`Hamming weight`) via SWAR parallel masks
81. Parity computation via folded XOR tree (`0` carries!)
82. Bit-deposit / bit-extract (`PDEP`/`PEXT`) parallel sparse unpacking
83. Morton / Z-order bit-interleaving for 2D spatial tile indexing
84. Inverse Morton decoding for row/col reconstruction from DDR3 stream
85. Hilbert-curve Gray-code incremental step update
86. Exact `ceil(log2(x))` via priority encoder on `x - 1`
87. Power-of-2 rounding (`next_pow2`) for hardware FIFO sizing
88. Fast integer log2 piecewise refinement for `LNS` encoding
89. Exact `a mod b` when `b = 2^k - 1` via iterative shift-add fold
90. Exact `a mod b` when `b = 2^k + 1` via alternating-sign fold
91. Exact `(a + b) mod m` branchless conditional subtract
92. Exact `(a - b) mod m` branchless conditional add
93. Exact average `floor((a+b)/2) = (a & b) + ((a ^ b) >> 1)` (no overflow!)
94. Exact saturating add/sub via sign-bit XOR overflow detection
95. Branchless absolute value `abs(x) = (x ^ m) - m` where `m = x >>> (w-1)`
96. Branchless `min/max` / `ReLU` via sign-mask select
97. Branchless clamp (`ReLU6`) via nested sign-mask predicates
98. Exact signum `{-1, 0, +1}` via `(x > 0) - (x < 0)`
99. Exact midpoint comparison preventing `(a+b)` overflow in binary search
100. Exact cyclic counter wrap via power-of-2 mask (zero comparator!)

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round01_top20.py`
1. `[EXACT]` RNS `{251, 253, 255}` carry-free mul+add (vs big int)
2. `[EXACT]` Mersenne $2^{13}-1$ shift-add mod reduction (0 divisions)
3. `[EXACT]` Fermat $2^8+1=257$ negate-fold reduction
4. `[EXACT]` Barrett division-free reduction
5. `[EXACT]` Montgomery modular multiplication
6. `[EXACT]` Exact cyclic `NTT` (`p = 12289`) convolution vs direct Conv
7. `[EXACT]` Base-3 ternary packing (`5` trits/byte = `1.6` b/w)
8. `[EXACT]` `CSD` minimal-Hamming constant encoding
9. `[EXACT]` `NAF` weight encoding nonzero-density reduction
10. `[EXACT]` Karatsuba 2-way mul (`4 → 3` sub-muls)
11. `[EXACT]` Dual numbers (`a + bε`) **exact forward-mode autodiff** (`d(x^3 + 2x)/dx`)
12. `[EXACT]` Hyperdual numbers **exact 2nd derivative** (`d²/dx²`)
13. `[EXACT]` Granlund-Montgomery constant division by `3, 5, 7, 10`
14. `[EXACT]` Newton `mod 2^16` multiplicative inverse
15. `[EXACT]` `GF(2^4)` multiplication table exactness (`256/256`)
16. `[EXACT]` Golden-ratio R1 quasi-random sequence vs LFSR discrepancy
17. `[EXACT]` Van der Corput bit-reversal discrepancy
18. `[EXACT]` Overflow-free average `(a&b) + ((a^b)>>1)`
19. `[EXACT]` Zeckendorf Fibonacci representation (no adjacent 1s)
20. `[EXACT]` Garner's mixed-radix RNS sign/magnitude conversion
