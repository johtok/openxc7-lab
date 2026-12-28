# Goal Round 5 — Optimization, Training Dynamics & Gradient-Free Methods (100 Ideas -> Top 20)

1. `SGD` with heavy-ball Polyak momentum
2. Nesterov accelerated gradient (`NAG`) lookahead
3. `Sign-SGD` 1-bit gradient update (XNOR-friendly!)
4. `Lion` evolved sign-momentum optimizer (`1` state buffer vs `2`!)
5. `Adagrad` diagonal adaptive step size
6. `RMSProp` exponential moving squared gradient
7. `Adam` / `AdamW` decoupled weight decay
8. `Adafactor` factored $O(M+N)$ second moments
9. `LARS` layerwise adaptive rate scaling
10. `LAMB` trust-ratio layerwise scaling for low-precision
11. `Muon` Newton-Schulz orthogonalized momentum update
12. `Shampoo` Kronecker-factored matrix preconditioning
13. `K-FAC` block-diagonal Fisher inverse approximation
14. `MeZO` zero-order 2-point finite-difference training
15. `SPSA` simultaneous perturbation stochastic approximation
16. `Direct Feedback Alignment (DFA)` fixed random feedback `B`
17. `Direct Random Target Projection (DRTP)` label-only feedback!
18. `Forward-Forward` local contrastive goodness updates
19. `Hebbian` / `Oja's rule` unsupervised local plasticity
20. `Online RLS` (Recursive Least Squares) last-layer adaptation
21. `LMS` (Least Mean Squares) ultra-cheap stochastic head update
22. `LoRA` low-rank adapter $W + \alpha AB$
23. `DoRA` weight-decomposed magnitude+direction LoRA
24. `VeRA` vector-based random frozen `A, B` LoRA (tiny RAM!)
25. `BitFit` bias-only fine-tuning (`< 0.1%` params!)
26. `IA3` learned multiplicative scaling vectors
27. `Prompt / Prefix` tuning with frozen backbone
28. `Straight-Through Estimator (STE)` for `BNN`/`MXFP4`
29. `Learned Step Size (LSQ)` gradient for quantizer scale
30. `EMA` / Polyak-Ruppert weight averaging
31. `SWA` / `SWAG` stochastic weight averaging snapshots
32. `Cosine annealing` LR schedule with linear warmup
33. `OneCycle` super-convergence LR schedule
34. `Gradient clipping` by value & global L2 norm
35. `Gradient accumulation` simulating big batches in tiny BRAM
36. `Gradient checkpointing` trading recompute for `4×` less RAM
37. `Reversible` residual backprop (`0` activation storage!)
38. `Lookahead` slow/fast weight synchronization
39. `SAM` (Sharpness-Aware Minimization) flat-minima perturbation
40. `Proximal gradient` soft-thresholding for $L_1$ sparsity induction
41. `ADMM` constrained quantization/pruning splitting
42. `Iterative Magnitude Pruning (IMP)` lottery-ticket mask
43. `Movement pruning` pruning weights moving toward zero
44. `Wanda` weight × activation-norm one-shot pruning
45. `OBD` / `OBS` second-order Hessian saliency pruning
46. `Knowledge Distillation (KD)` KL logit matching into tiny FPGA net
47. `Self-distillation` Born-Again network generation
48. `Mixup` / `CutMix` linear data interpolation regularization
49. `Label smoothing` calibration + generalization boost
50. `DropPath` / stochastic depth skipping layers during train
51. `Dropout` Bernoulli mask via free LFSR bits
52. `Spectral normalization` constraining Lipschitz constant
53. `Weight decay` folded into shift `w -= w >> k` (`0` mults!)
54. `Decoupled` bias/LayerNorm weight-decay exclusion
55. `Kahan` compensated `BF16` master-weight accumulation
56. `Stochastic rounding` (`SR`) unbiased low-bit updates
57. `Dynamic loss scaling` power-of-2 shift preventing FP16 underflow
58. `Per-layer` precision warmup (`MXFP4 → BF16` finish)
59. `Natural gradient` Fisher-metric steepest descent
60. `Mirror descent` exponentiated gradient on probability simplex
61. `Frank-Wolfe` projection-free conditional gradient
62. `Coordinate descent` 1-row-at-a-time BRAM-friendly updates
63. `Block coordinate descent` tile-level sequential training
64. `Anderson acceleration` mixing past iterates for faster convergence
65. `Heavy-ball` optimal momentum $\beta = ((\sqrt{\kappa}-1)/(\sqrt{\kappa}+1))^2$
66. `Polyak step size` $(f(x)-f^*)/\|g\|^2$ (tuning-free!)
67. `Barzilai-Borwein` curvature step size from 2 gradients
68. `L-BFGS` limited-memory quasi-Newton secant pairs
69. `Gauss-Newton` positive-definite curvature approximation
70. `Levenberg-Marquardt` damped least squares interpolation
71. `Trust-region` dogleg step bounding
72. `Simulated annealing` Metropolis escape for discrete weights
73. `Genetic / Evolutionary` strategy (`ES`) parallel population eval
74. `CEM` (Cross-Entropy Method) elite distribution fitting
75. `CMA-ES` covariance adaptation for tiny hyperparam spaces
76. `Bayesian optimization` (`GP` + `EI`) P&R / LR tuning
77. `Hyperband` / `ASHA` aggressive early stopping of bad trials
78. `Optuna TPE` tree-structured Parzen estimator
79. `Curriculum learning` easy-to-hard sample ordering
80. `Hard-example mining` focusing updates on high-loss samples
81. `Importance sampling` gradient-norm variance reduction
82. `SVRG` stochastic variance-reduced gradient
83. `SARAH` recursive variance-reduced gradient
84. `Control variates` baseline subtraction in `MeZO`/RL
85. `Antithetic sampling` `+z / -z` paired perturbations
86. `Quasi-Monte-Carlo` Sobol/R1 perturbations in `MeZO`
87. `Async Hogwild!` lock-free multi-node weight updates
88. `Federated Averaging (FedAvg)` across 4× `EBAZ4205` nodes
89. `Error-feedback Sign-SGD` accumulating dropped quantization residual!
90. `Delayed gradient` pipelined stale-weight tolerance
91. `Layer-freezing` progressive unfreezing saving backward compute
92. `Online PCA` (`Oja` rule) streaming feature compression
93. `Online k-means` streaming prototype clustering
94. `Perceptron` margin update for integer-only classifiers
95. `Winnow` multiplicative weight update for sparse binary inputs
96. `PA` (Passive-Aggressive) closed-form online update
97. `AROW` confidence-weighted online classification
98. `Logit-adjustment` class-imbalance correction
99. `Temperature scaling` post-hoc calibration (1 scalar!)
100. `Early-stopping` patience check saving wasted epochs

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round05_top20.py`
1. `[APPROX]` `Lion` sign-momentum vs `Adam` memory & convergence
2. `[APPROX]` `Sign-SGD` with **error-feedback** vs naive `Sign-SGD`
3. `[APPROX]` `DRTP` (Direct Random Target Projection — label-only bwd!)
4. `[APPROX]` `VeRA` (frozen random `A,B` + trainable vectors, tiny RAM!)
5. `[EXACT]` `Sherman-Morrison` online `RLS` last-layer update
6. `[APPROX]` `Oja's rule` online PCA principal eigenvector
7. `[EXACT]` `Polyak` optimal momentum on ill-conditioned quadratic
8. `[APPROX]` `L1` proximal soft-thresholding inducing exact sparsity
9. `[APPROX]` `EMA` shift-add weight averaging smoothing loss variance
10. `[EXACT]` `Polyak step size` on convex quadratic
11. `[EXACT]` `Barzilai-Borwein` curvature step size
12. `[APPROX]` `SPSA` simultaneous perturbation gradient
13. `[EXACT]` `Antithetic` `+z/-z` variance reduction in `MeZO`
14. `[APPROX]` `SAM` sharpness-aware perturbation step
15. `[EXACT]` `Weight decay` power-of-2 shift equivalence
16. `[APPROX]` `BitFit` bias-only adaptation param reduction (`>95%`)
17. `[APPROX]` `Wanda` (`|W| * ||X||_2`) pruning vs magnitude pruning
18. `[EXACT]` `Gradient accumulation` exact equivalence to big batch
19. `[APPROX]` `Winnow` multiplicative update on sparse binary features
20. `[EXACT]` `Lookahead` slow-weight interpolation stability
