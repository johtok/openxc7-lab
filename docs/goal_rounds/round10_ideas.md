# Goal Round 10 — Modern ML Architectures & Distributed Small-Lab Clusters (100 Ideas -> Top 20)

1. `FlashAttention` tiled online-softmax (zero $N×N$ BRAM!)
2. `Linear Attention` $\phi(Q)(\phi(K)^T V)$ ($O(N)$ vs $O(N^2)$!)
3. `Mamba` / `S4` selective state-space scan ($O(N)$!)
4. `RoPE` rotary positional embedding (`CORDIC` sin/cos!)
5. `ALiBi` linear attention bias (zero trig, 1 add!)
6. `Grouped-Query Attention (GQA)` shrinking KV cache `4–8×`
7. `Multi-Query Attention (MQA)` single shared K/V head
8. `KV-cache` `MXFP4` quantization (`7.1×` smaller cache!)
9. `Sliding-window` attention bounded BRAM ring buffer
10. `RMSNorm` skipping mean subtraction vs `LayerNorm`
11. `SwiGLU` gated FFN fused multiply-activate
12. `GeGLU` gated FFN with `GELU(1.702x)`
13. `MobileNetV2` inverted residual + `ReLU6`
14. `MobileNetV3` `hard-swish` + Squeeze-and-Excite (`SE`)
15. `ShuffleNet` channel-shuffle zero-cost wire permutation!
16. `GhostNet` cheap depthwise feature generation (`2×` fewer MACs!)
17. `SqueezeNet` `1×1` fire-module bottleneck compression
18. `EfficientNet` compound depth/width/resolution scaling
19. `ConvNeXt` `7×7` depthwise + inverted bottleneck
20. `ResNet` skip-add fusion keeping residual in BRAM
21. `DenseNet` concatenation via pointer-offset addressing
22. `LSTM` 4-gate fused matrix burst (`HP0+HP1`)
23. `CIFG` coupled input-forget gate (`−25%` MACs)
24. `GRU` 3-gate recurrent cell (`−25%` MACs & BRAM)
25. `Delta-LSTM` event-driven `|Δx_t| < ε` skipping
26. `IndRNN` independent per-neuron diagonal recurrence
27. `SRU` Simple Recurrent Unit parallelizable scan
28. `QRNN` Quasi-Recurrent Conv + pooling gate
29. `TCN` dilated causal 1D Conv (zero RNN bottleneck!)
30. `WaveNet` gated dilated `tanh * sigmoid` audio block
31. `Conformer` macaron FFN + MHSA + DWConv speech block
32. `Whisper-tiny` mel-spectrogram + encoder-only edge KWS
33. `KWS` streaming 1D Conv (`100 MHz` live on EBAZ4205!)
34. `MoE` (Mixture of Experts) top-1/top-2 sparse routing
35. `Switch Transformer` top-1 expert routing (1 active tile!)
36. `Early-exit` multi-branch confidence gating
37. `Token merging (ToMe)` fusing redundant patches
38. `Speculative decoding` draft-verify speedup
39. `Prefix caching` reusing shared system prompt KV
40. `RAG` binary/Hamming vector retrieval on `LUT6` XNOR!
41. `Graph Neural Net (GCN)` sparse `SpMM` message passing
42. `GAT` attention-weighted neighbor aggregation
43. `PointNet` permutation-invariant max-pool over 3D clouds
44. `Diffusion` step-distilled consistency model (1–4 steps!)
45. `Autoencoder` bottleneck anomaly detection at the edge
46. `VAE` reparameterization trick via free LFSR noise
47. `MLP-Mixer` token-mixing + channel-mixing pure GEMMs
48. `ResMLP` affine-only norm (zero runtime variance!)
49. `PatchTST` time-series patch transformer
50. `DLinear` decomposed trend/seasonal linear forecaster
51. `ESN` (Echo State Network) frozen random reservoir (`0` bwd!)
52. `SNN` (Spiking Neural Network) event-driven integrate-and-fire
53. `LIF` leaky integrate-and-fire neuron (`v -= v >> k`)
54. `STDP` local spike-timing-dependent plasticity
55. `Hyperdimensional Computing (HDC)` 1024-bit XNOR bundling!
56. `Binary Decision Tree` / `Random Forest` pure `LUT6` comparators
57. `XGBoost` threshold forest compiled straight to `LUT6`
58. `Kalman filter` `2×2` tracking on `DSP48E1`
59. `Particle filter` parallel LFSR resampling on FPGA
60. `MPC` tiny quadratic-program control loop (< 10 µs!)
61. `PID` fixed-point neural hybrid controller
62. `Viterbi` trellis dynamic programming in `BRAM`
63. `CTC` greedy beam-1 decoding on-chip
64. `Mel-filterbank` triangular sparse weights (`0` DSPs!)
65. `STFT` windowed FFT streaming audio front-end
66. `Sobel` / `Canny` `3×3` edge preprocessing in `SRLC32E`
67. `Optical flow` Lucas-Kanade tiny `2×2` solver
68. `Bilateral` edge-preserving denoise LUT
69. `Histogram equalization` CDF lookup in `RAMB18E1`
70. `Color-space` YCbCr conversion in 3 shift-adds
71. `JPEG` `8×8` DCT + zigzag + RLE compression core
72. `Anomaly` Mahalanobis distance `x^T Σ^-1 x` in `BRAM`
73. `K-NN` streaming Hamming search (`3.02 TOP/s` BNN fabric!)
74. `SVM` RBF kernel approximated via Random Fourier Features
75. `Logistic regression` online SGD head (`1` `DSP48E1`!)
76. `4-node` `$60` `EBAZ4205` pipeline-parallel Ethernet ring
77. `8-node` `$120` cluster (`15.8 GiB/s` DDR3, `640 DSP`, `24 TOP/s` BNN!)
78. `FedAvg` nightly parameter sync across bench boards
79. `Model-soup` uniform weight averaging of checkpoints
80. `SLERP` spherical interpolation between two adapters
81. `Task-arithmetic` additive LoRA vector merging
82. `TIES-merging` sign-consensus adapter combination
83. `Quantization-aware` LoRA (`QLoRA`: `MXFP4` base + `BF16` LoRA)
84. `Zero-bubble` 1F1B pipeline schedule across nodes
85. `Micro-batch` gradient accumulation hiding sync latency
86. `Checkpointed` layer replay verification on-board
87. `OpenXC7` reproducible CI regression suite
88. `Single-command` `ONNX → OpenXC7 → EBAZ4205` deployment
89. `Live` `dashboard.html` Pareto explorer
90. `Energy` efficiency `GOP/s/W` telemetry (`EBAZ4205` ~`2–3 W`!)
91. `Cost` efficiency `GOP/s/$` vs RTX/Jetson/RPi5
92. `Deterministic` jitter-free `< 10 µs` industrial inference
93. `Air-gapped` offline privacy-preserving lab compute
94. `Radiation-tolerant` TMR voting on critical control FSMs
95. `Modular` plug-in `rtl/fp/` library for university courses
96. `Formal` Bitwuzla proof badges on every arithmetic primitive
97. `Dual-precision` serving (`MXFP4`) + calibration (`BF16`)
98. `Automated` hardware-in-the-loop (`HIL`) unit testing
99. `Cross-device` portability (`XC7Z010 → XC7Z020 → XC7K325T`)
100. `Zero-license` fully open-source ML acceleration stack

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round10_top20.py`
1. `[EXACT]` `FlashAttention` online tiled softmax vs dense $O(N^2)$
2. `[EXACT]` `Linear Attention` associativity $(Q K^T) V = Q (K^T V)$
3. `[EXACT]` `Mamba`/SSM selective recurrence vs parallel scan
4. `[EXACT]` `RoPE` rotary embedding norm preservation (`||R(x)|| == ||x||`)
5. `[EXACT]` `ALiBi` linear bias memory saving vs learned pos emb
6. `[EXACT]` `GQA` KV-cache memory reduction (`8×` smaller!)
7. `[EXACT]` `RMSNorm` vs `LayerNorm` op saving & scale invariance
8. `[EXACT]` `ShuffleNet` channel-shuffle exact involution (`0` LUTs!)
9. `[EXACT]` `GhostNet` depthwise feature-gen MAC reduction (`2.0×`)
10. `[EXACT]` `Switch MoE` top-1 routing compute reduction (`4.0×`)
11. `[EXACT]` `LIF` spiking neuron leak `v -= v >> 3` (`0` mults!)
12. `[EXACT]` `HDC` 1024-bit XNOR hypervector bundling & similarity
13. `[EXACT]` `QLoRA` memory ratio (`MXFP4` base + `BF16` r=4 adapter!)
14. `[EXACT]` `Task-arithmetic` / `Model-soup` weight averaging
15. `[EXACT]` `SLERP` unit-norm spherical interpolation
16. `[EXACT]` `DLinear` trend/seasonal moving-avg decomposition
17. `[EXACT]` `1F1B` pipeline schedule bubble fraction (`(P-1)/(M+P-1)`)
18. `[EXACT]` `GOP/s/$` honest comparison (`$15` EBAZ4205 BNN/UINT1/BF16/HP0)
19. `[EXACT]` `XC7K325T` `1.01 TOP/s` dense `BF16` portability check
20. `[EXACT]` `8-node $120` cluster linear scaling check
