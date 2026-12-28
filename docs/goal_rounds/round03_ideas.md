# Goal Round 3 — Numerical Analysis, Approximation Theory & Function Evaluation (100 Ideas -> Top 20)

1. Remez equioscillation minimax polynomial for `tanh`
2. Remez minimax polynomial for `sigmoid`
3. Chebyshev series approximation of `exp(x)` on `[-4, 0]`
4. Chebyshev approximation of `GELU`
5. Padé `[2/2]` rational approximation of `exp(x)`
6. Padé `[3/2]` rational approximation of `tanh(x)`
7. Horner's rule nested evaluation (`DSP48E1` fused MACC)
8. Estrin's parallel polynomial tree evaluation (low latency!)
9. Clenshaw recurrence for Chebyshev polynomial sums
10. B-spline cubic interpolation of smooth activations
11. Catmull-Rom spline table evaluation for `SiLU`/`Swish`
12. Piecewise-linear (`PWL`) uniform-segment `sigmoid`
13. Non-uniform adaptive `PWL` `exp`/`log` (dense near curvature!)
14. Piecewise-quadratic `softmax` base-2 `2^x`
15. `CORDIC` hyperbolic `sinh`/`cosh`/`tanh` (shift-add only!)
16. `CORDIC` vectoring mode for `sqrt(x^2 + y^2)` / LayerNorm
17. `CORDIC` circular mode for `RoPE` rotary embeddings (`sin`/`cos`!)
18. Quake III fast inverse sqrt (`0x5f3759df` + 1 Newton step)
19. `BF16` fast inverse sqrt via exponent halving + 1 Newton step
20. Goldschmidt division (parallel multiply iterations)
21. Newton-Raphson reciprocal `1/x` with seed LUT
22. Exact online softmax (`FlashAttention` running `m_i, l_i`)
23. Safe softmax max-subtraction preventing `exp` overflow
24. Base-2 softmax (`2^{x * log2(e)}`) splitting integer shift + fractional LUT
25. `LogSumExp` trick in `BF16` for stable cross-entropy
26. Kahan compensated summation in `BF16` master weights
27. Neumaier improved Kahan summation (handles `|dx| > |sum|`)
28. Klein second-order compensated summation (`2×` guard precision!)
29. Pairwise / cascade summation (`O(ε log N)` vs `O(ε N)` error!)
30. Kulisch exact fixed-point superaccumulator (`0` intermediate rounding)
31. TwoSum error-free transformation (`(s, e) = a + b` exact!)
32. FastTwoSum when `|a| >= |b|` (`3` ops vs `6`!)
33. Dekker-Veltkamp split exact multiplication error term (`FMA`-free)
34. Mixed-precision iterative refinement (`BF16` solve, `FP32` residual)
35. Stochastic rounding error-bound $O(\varepsilon \sqrt{N})$ vs $O(\varepsilon N)$
36. Dithered quantization (triangular PDF dither whitening errors!)
37. Noise-shaping delta-sigma quantizer for audio/KWS streams
38. Welford single-pass online mean & variance (LayerNorm/BN!)
39. Chan's parallel variance merge across distributed tiles
40. Online exponential moving average (`EMA`) with power-of-2 $\alpha = 2^{-k}$
41. Savitzky-Golay polynomial smoothing filter (FIR coefficients)
42. Richardson extrapolation canceling leading truncation error
43. Romberg integration via repeated Richardson
44. Aitken $\Delta^2$ sequence acceleration for fixed-point solvers
45. Steffensen's derivative-free root finding
46. Secant method for monotonic inverse activation LUT calibration
47. Brent's bracketed root finder for optimal clip threshold
48. Golden-section search for quantization step size
49. Cubic Hermite interpolation matching value AND derivative
50. Lanczos resampling kernel for audio/image resizing
51. `erf(x)` Abramowitz-Stegun polynomial (`GELU`!)
52. `erfc(x)` continued-fraction tail approximation
53. Gamma / log-gamma Stirling approximation
54. `Softplus` `log(1 + exp(x))` branch-stable `max(x,0) + log1p(exp(-|x|))`
55. `Mish` `x * tanh(softplus(x))` PWL table
56. `SwiGLU` gated activation fusion
57. `RMSNorm` skipping mean subtraction vs `LayerNorm`
58. `GroupNorm` spatial-block Welford variance
59. `InstanceNorm` per-channel running stats
60. `Cosine` similarity via normalized inner product
61. `L1` / Manhattan distance approximation to `L2` (zero mults!)
62. Alpha-max-plus-beta-min magnitude estimator (`0.96|a|+0.40|b|`)
63. Piecewise-constant `log2` Mitchell approximation (fractional mantissa!)
64. Mitchell's multiplier (log-domain add, error `< 11%`, `0` DSPs!)
65. Error-corrected Mitchell multiplier (1 LUT term → `< 1%` error!)
66. Exact `sin`/`cos` range reduction mod `2π` (Cody-Waite)
67. Bhaskara I `sin(x)` rational approximation (`< 0.16%` error!)
68. Fast `atan2` polynomial for polar/phase audio features
69. `Bessel` $I_0$ approximation for Kaiser window FIR design
70. Exponential-of-negative table splitting coarse + fine LUTs
71. Taylor order-3 `1/(1+e^-x)` near origin
72. Maclaurin `ln(1+x)` with range-halving `x = 2^k m`
73. Fixed-point saturating `mul` with symmetric rounding
74. Dynamic range scaling (block-exponent tracking)
75. Condition-number estimation before matrix inversion
76. Forward/backward error stability check (Higham)
77. Pivoted Gaussian elimination stability bound
78. Spectral-norm clipping via 2 power iterations
79. Huber loss smooth `L1`/`L2` transition
80. Smooth `L1` exact PWL gradient
81. Focal loss scaling `(1-p)^γ` integer approximation
82. Temperature-scaled softmax calibration
83. Label-smoothing entropy regularization
84. Gradient clipping by global L2 norm (`alpha-max` approx)
85. Cosine learning-rate schedule via `CORDIC` / LUT
86. Polynomial warmup LR schedule (shift-only!)
87. Exponential LR decay `lr *= 1 - 2^-k` (zero mults!)
88. Inverse-time LR decay via 1-step Newton reciprocal
89. Trapezoidal numerical integration for neural ODEs
90. RK2 midpoint ODE step (2× accuracy vs Euler)
91. Symplectic leapfrog integrator (energy-conserving!)
92. Finite-difference Hessian diagonal estimate
93. Centered difference `(f(x+h)-f(x-h))/2h` ($O(h^2)$ error!)
94. Complex-step derivative $\text{Im}(f(x+ih))/h$ (**0 cancellation error!**)
95. Barycentric Lagrange interpolation stability
96. Bernstein polynomial positivity-preserving approximation
97. Rational Chebyshev (`AAA`) adaptive pole approximation
98. Asymptotic tail guard preventing `NaN`/`Inf` in `BF16`
99. Subnormal flush-to-zero (`FTZ`) error bound analysis
100. Exact `ulp` distance metric for verifying RTL vs FP32

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round03_top20.py`
1. `[APPROX]` Chebyshev degree-5 `exp(x)` on `[-2, 2]`
2. `[APPROX]` Padé `[2/2]` rational `exp(x)` on `[-2, 2]`
3. `[APPROX]` Padé `[3/2]` rational `tanh(x)` on `[-3, 3]`
4. `[EXACT]` Horner vs Estrin polynomial evaluation equivalence
5. `[APPROX]` `CORDIC` circular `cos`/`sin` (16 shift-add iters, `RoPE`!)
6. `[APPROX]` `CORDIC` hyperbolic `tanh` check
7. `[APPROX]` Quake fast inverse sqrt + 1 Newton step
8. `[EXACT]` Online softmax (`FlashAttention` streaming `m, l`) vs batch softmax
9. `[EXACT]` TwoSum error-free transformation (`a + b == s + e`!)
10. `[EXACT]` Neumaier compensated summation vs naive
11. `[EXACT]` Pairwise summation error reduction vs sequential
12. `[EXACT]` Welford single-pass online mean/variance vs 2-pass
13. `[EXACT]` Chan's parallel variance merge
14. `[APPROX]` Mitchell log-domain multiplier vs error-corrected Mitchell
15. `[APPROX]` Bhaskara I rational `sin(x)` on `[0, π]`
16. `[APPROX]` Alpha-max-plus-beta-min magnitude estimator
17. `[EXACT]` Complex-step derivative (**zero cancellation error!**)
18. `[EXACT]` Branch-stable `Softplus` vs naive `log(1+exp(x))` at `x=100`
19. `[APPROX]` `erf` Abramowitz-Stegun polynomial (`GELU`)
20. `[EXACT]` Power-of-2 exponential LR decay `lr -= lr >> k`
