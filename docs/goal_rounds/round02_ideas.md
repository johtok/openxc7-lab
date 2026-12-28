# Goal Round 2 — Abstract Algebra, Group Theory & Structured Linear Algebra (100 Ideas -> Top 20)

1. Circulant matrix-vector product via 1D FFT ($O(N \log N)$)
2. Block-circulant neural layer with shared DFT twiddles
3. Toeplitz matrix-vector product via 2N circulant embedding
4. Hankel matrix-vector product via column-reversed Toeplitz
5. Kronecker product factorization $W = A \otimes B$ (zero full materialization!)
6. Sum of Kronecker products (`KRON`) for rank-$r$ tensor layers
7. Monarch butterfly factorization ($O(N^{1.5})$ exact structured FC)
8. Kaleidoscope (`K-matrix`) recursive butterfly layer
9. Fast Walsh-Hadamard Transform (`FWHT`) mult-free $\pm 1$ mixing
10. Block-diagonal + Low-Rank (`B+L`) hybrid linear layer
11. Skew-symmetric matrix ($W = -W^T$) Halving parameters + unitary Cayley map
12. Cayley orthogonal transform $(I - A)(I + A)^{-1}$ for stable RNNs
13. Householder reflection product ($I - 2vv^T$) $O(kN)$ orthogonal layer
14. Givens rotation cascade ($2\times 2$ plane rotations) for systolic QR
15. Hessenberg tridiagonal reduction cutting eigenvalue cost $O(N^3) \to O(N^2)$
16. Quaternion Hamilton product (`16 → 8` real muls or 4D coupled channels)
17. Octonion non-associative 8D hypercomplex linear layer
18. Complex-valued linear layer via Gauss 3-multiply trick (`4 → 3` muls!)
19. Strassen `2×2` block matrix multiply (`8 → 7` block muls)
20. Winograd `F(2×2, 3×3)` bilinear transform (`36 → 16` muls)
21. Winograd `F(4×4, 3×3)` bilinear transform (`144 → 36` muls)
22. Sherman-Morrison rank-1 inverse update (O($N^2$) vs O($N^3$) RLS!)
23. Woodbury matrix identity for low-rank Gram inversion
24. Schur complement block elimination for coupled linear systems
25. Cholesky decomposition $A = LL^T$ for SPD covariance preconditioning
26. `LDL^T` square-root-free symmetric factorization
27. `LU` factorization with partial pivoting for on-chip solve
28. Gram-Schmidt / Modified Gram-Schmidt orthogonalization
29. Block power iteration for dominant singular subspace
30. Lanczos tridiagonalization for sparse matrix-vector eigenestimates
31. Arnoldi iteration for non-symmetric Krylov subspace
32. Conjugate Gradient (`CG`) solver in fixed-point BRAM
33. BiCGSTAB for non-symmetric linear systems
34. GMRES restarted Krylov solver for Newton steps
35. Jacobi iterative diagonal-dominant solver (100% parallel!)
36. Gauss-Seidel red-black checkerboard parallel relaxation
37. Successive Over-Relaxation (`SOR`) optimal $\omega$ tuning
38. Algebraic Multigrid (`AMG`) coarse-grid prolongation/restriction
39. Spectral radius Gershgorin disc bound for fixed-point stability
40. Perron-Frobenius nonnegative eigenvalue scaling
41. SVD Eckart-Young-Mirsky optimal rank-$r$ truncation
42. Randomized SVD (oversampled Gaussian sketch)
43. Interpolative Decomposition (`ID`) selecting real column subsets
44. `CUR` decomposition preserving original weight sparsity
45. Nonnegative Matrix Factorization (`NMF`) multiplicative updates
46. Higher-Order SVD (`HOSVD` / Tucker-3) for Conv tensors
47. Tensor-Train (`TT`) matrix-product operator compression
48. CP / CANDECOMP polyadic rank-1 outer-product sum
49. Khatri-Rao columnwise Kronecker product for CP updates
50. Hadamard elementwise product associativity fusion
51. Lie algebra $\mathfrak{so}(n)$ exponential map parameterization
52. Matrix exponential via Padé `[m/m]` scaling-and-squaring
53. Cayley-Hamilton theorem expressing $A^n$ via lower powers
54. Companion matrix representation of linear recurrence filters
55. Vandermonde structured polynomial interpolation matrix
56. Cauchy matrix displacement-rank fast matvec
57. Pascal matrix exact binomial transform (`∑` coefficients!)
58. Haar wavelet lifting transform (integer-reversible, 0 mults!)
59. Daubechies D4 lifting scheme (exact invertible Conv pooling!)
60. Discrete Sine Transform (`DST`) boundary-matched filter bank
61. Discrete Hartley Transform (`DHT`, real-only FFT alternative!)
62. Goertzel single-bin DFT recurrence (1 MAC/sample!)
63. Chirp-Z transform for arbitrary non-power-of-2 spectral bins
64. Polynomial matrix multiplication over $\mathbb{F}_p[x]$
65. Group convolution over dihedral group $D_4$ (8× weight sharing!)
66. Cyclic group $C_4$ equivariant `3×3` Conv kernel tie
67. Permutation-equivariant DeepSets sum-pooling fusion
68. Antisymmetric determinant attention bias
69. Block-triangular causal mask exploiting zero upper half
70. Banded matrix storage skipping zero diagonals outside bandwidth $b$
71. Symmetric matrix upper-triangle-only storage (`2×` BRAM saving!)
72. Skew-circulant convolution eliminating DC aliasing
73. Double-coset symmetry reduction of graph adjacency
74. Bilinear pooling low-rank tensor sketch (`Compact Bilinear`)
75. Outer-product associative memory (Hopfield / linear attention state)
76. Matrix sign function via Newton-Schulz iteration (`Muon` optimizer!)
77. Polar decomposition $W = U H$ via coupled Newton-Schulz
78. Procrustes optimal orthogonal alignment between teacher/student
79. Sinkhorn-Knopp iterative doubly-stochastic matrix normalization
80. Bregman matrix divergence projection onto simplex
81. Tropical (`min-plus` / `max-plus`) semiring morphology Conv
82. Boolean matrix multiplication (`BMM`) via `AND`/`OR` popcount
83. Bit-sliced `GF(2)` Gaussian elimination for parity checks
84. Wreath-product hierarchical symmetry sharing
85. Clifford geometric algebra (`Cl(3,0)`) 3D multivector layer
86. Dual-quaternion rigid-body SE(3) neural kinematics
87. Toeplitz-block-Toeplitz (`TBT`) 2D convolution embedding
88. Kronecker-factored Fisher approximation (`K-FAC`) block inverse
89. Diagonal-plus-low-rank (`DPLR`) HiPPO/S4 state matrix
90. Companion-to-modal diagonalization for parallel SSM scan
91. Exact associative scan (`Blelloch`) for parallel linear recurrences
92. Nilpotent shift matrix $N^k = 0$ for finite-horizon FIR
93. Idempotent projection $P^2 = P$ subspace filtering
94. Involutory matrix $M^2 = I$ exact self-inverse transform
95. Moore-Penrose pseudoinverse via ridge $(A^T A + \lambda I)^{-1} A^T$
96. Tikhonov regularization folding into diagonal bias
97. Subspace projection avoiding full-rank matvec in LoRA
98. Block-orthogonal Hadamard-Kronecker preconditioner
99. Algebraic trace estimator (`Hutchinson` $\pm 1$ probe vectors)
100. Exact determinant via Bareiss fraction-free elimination

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round02_top20.py`
1. `[EXACT]` Circulant matvec via FFT (`O(N log N)`)
2. `[EXACT]` Toeplitz matvec via `2N` circulant embedding
3. `[EXACT]` Kronecker product `A ⊗ B` factored matvec (no full matrix!)
4. `[EXACT]` `FWHT` orthogonal involution (`H @ H == I`, `0` mults!)
5. `[EXACT]` Complex multiply Gauss `3`-mul trick (`4 → 3` DSPs)
6. `[EXACT]` Strassen `2×2` block matmul (`8 → 7` sub-muls)
7. `[EXACT]` Sherman-Morrison rank-1 inverse update
8. `[EXACT]` Householder reflection orthogonality (`Q^T Q == I`)
9. `[EXACT]` Cayley transform skew-symmetric orthogonality
10. `[EXACT]` Newton-Schulz orthogonalization (`Muon`-style `U^T U ≈ I`)
11. `[EXACT]` Haar wavelet lifting (perfect integer reconstruction!)
12. `[EXACT]` `D4` dihedral symmetry weight tie (`8×` smaller!)
13. `[EXACT]` Upper-triangle symmetric matvec (`2×` BRAM saving!)
14. `[EXACT]` Blelloch parallel associative scan (exact linear recurrence!)
15. `[EXACT]` Hutchinson trace estimator ($\text{tr}(A)$ via $\pm 1$ probes)
16. `[EXACT]` `Cholesky` $A = LL^T$ SPD factorization
17. `[EXACT]` `Sinkhorn-Knopp` doubly-stochastic row/col convergence
18. `[EXACT]` Banded matrix matvec skipping zero off-diagonals
19. `[EXACT]` Tropical `max-plus` semiring matrix product
20. `[EXACT]` `Woodbury` identity low-rank inverse exactness
