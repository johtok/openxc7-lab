# Goal Round 4 — Information Theory, Source Coding & Sparse Compression (100 Ideas -> Top 20)

1. Canonical Huffman coding of `E8M0` shared exponents
2. `Golomb-Rice` unary+remainder coding for Laplacian weight residuals
3. Exp-Golomb universal code for variable-length sparse run lengths
4. Elias Gamma code for small positive stride/offset metadata
5. Elias Delta code for medium-range index gaps
6. `rANS` (range Asymmetric Numeral Systems) tableless streaming decode
7. `tANS` (tabled ANS) single-LUT weight decoder in `RAMB18E1`
8. Arithmetic coding with 16-bit integer renormalization
9. Zero-run-length (`RLE`) bitmask encoding for sparse `MXFP4` blocks
10. CSR (Compressed Sparse Row) pointer-delta compression
11. CSC (Compressed Sparse Column) for transposed backward reads
12. COO coordinate bit-packing for extreme (`>98%`) sparsity
13. Hierarchical 2-level bitmap (coarse 8-bit block + fine 8-bit mask)
14. `2:4` semi-structured sparsity 2-bit index metadata
15. `1:4` semi-structured sparsity 2-bit single-index select
16. `2:8` semi-structured sparsity 3-bit pair select
17. Delta encoding between consecutive sorted sparse column indices
18. ZigZag signed-to-unsigned mapping `(x << 1) ^ (x >> 31)`
19. `LEB128` varint encoding for ONNX shape/metadata headers
20. Bitplane slicing (MSB-first progressive inference!)
21. Bit-shuffle transpose for higher compression of `BF16` exponents
22. Byte-plane separation (`exp` plane vs `mant` plane)
23. `LZ77` sliding-window dictionary decode inside `HP0` read pipeline
24. `LZ4` fast byte-aligned hardware decompressor
25. `BWT` (Burrows-Wheeler Transform) offline weight reordering
26. `MTF` (Move-to-Front) coding post-BWT for low entropy
27. `Vector Quantization (VQ)` 256-entry `RAMB18E1` codebook (`2×–8×`)
28. `Product Quantization (PQ)` subspace codebooks (`8–32×`)
29. `Additive Quantization` sum of 2 small codebooks
30. `Residual VQ (RVQ)` 2-stage coarse+fine weight codebook
31. `Lloyd-Max` optimal Gaussian scalar quantizer centroids
32. `Companding` ($\mu$-law / A-law) for dynamic audio KWS inputs
33. `Shannon entropy` $H(X)$ layerwise bit-budget estimator
34. `KL-divergence` $D_{KL}(P \| Q)$ optimal clip threshold selection
35. `Jensen-Shannon` divergence activation distribution shift detector
36. `Mutual Information` pruning of redundant feature channels
37. `Rate-Distortion` Lagrangian $D + \lambda R$ optimal mixed-precision solver
38. `Kraft-McMillan` prefix-code feasibility check in hardware decoder
39. `Gilbert-Elliott` burst-error channel model for overclocked DDR3
40. `CRC-8` / `CRC-16` / `CRC-32` streaming DMA integrity verification
41. `SECDED` `(72,64)` ECC on critical BRAM weight banks
42. `Reed-Solomon` symbol correction for noisy serial links
43. `Fletcher-32` lightweight software/hardware checksum
44. `Bloom filter` fast approximate membership for sparse KV/index cache
45. `Count-Min Sketch` frequency estimation for heavy-hitter outliers
46. `HyperLogLog` cardinality estimate of unique quantized activations
47. `MinHash` signature similarity for layer weight deduplication
48. `SimHash` sign-random-projection nearest-neighbor lookup
49. `Hamming distance` XOR+popcount matching in `LUT6`
50. `Jaccard similarity` bitwise `AND/OR` popcount
51. `Cross-entropy` loss optimal bit-budget lower bound
52. `Perplexity` metric tracking across quantized language heads
53. `SNR` / `SQNR` (`6.02·B + 1.76 dB`) theoretical quantizer baseline
54. `PSNR` image feature-map reconstruction fidelity
55. `SSIM` structural similarity for vision autoencoder compression
56. `Differential Pulse-Code Modulation (DPCM)` audio/sensor compression
57. `Adaptive DPCM (ADPCM)` variable step-size streaming delta
58. `Linear Predictive Coding (LPC)` autoregressive residual compression
59. `K-means++` smart initialization for weight clustering
60. `Entropy-regularized` optimal transport weight assignment
61. `Fixed-width` pack-of-5 `trits` in 8 bits (`1.60` vs `1.585` theoretical!)
62. `Base-6` / `base-12` radix packing for non-power-of-2 codebooks
63. `ANS` interleaved 4-way parallel state decode (breaks loop dep!)
64. `Unary` prefix decoding via `TZC`/`LZC` in 1 clock cycle
65. `Fibonacci` universal code (self-synchronizing `11` delimiter!)
66. `Truncated binary` coding for uniform non-power-of-2 alphabet sizes
67. `Tunstall` fixed-to-variable-length inverse prefix code (1-cycle decode!)
68. `Fano` suboptimal top-down prefix tree (fast compiler build)
69. `Canonical` prefix length-limited Huffman (`L_max <= 8` LUT!)
70. `Static` shared codebook across multiple homogeneous layers
71. `Weight-tying` (input embedding == output head, `2×` saving!)
72. `Dictionary sharing` across repeated MobileNet depthwise blocks
73. `Zero-page` DDR3 elision skipping all-zero weight tiles
74. `Differential checkpointing` storing `W_t - W_{t-1}` sparse deltas
75. `Sign-bit` plane extraction for fast XNOR correlation search
76. `Gray-code` differential encoding minimizing bit flips on bus
77. `Bus-invert` coding reducing toggle power on high-fanout nets
78. `XOR-delta` adjacent row encoding inside weight BRAM
79. `Column-sorted` sparsity ordering maximizing burst density
80. `Block-max` exponent differential coding (`e_i - e_{i-1}`)
81. `Context-adaptive` binary arithmetic (`CABAC`-lite) for flags
82. `Run-length` encoding of consecutive identical `E8M0` scales
83. `Predictive` exponent coding (`e_i - median(neighbors)`)
84. `Sparsity-aware` memory coalescing across 4-bit lanes
85. `Packed` metadata + payload interleaved 128B DMA frames
86. `Outlier` exception side-table (store 99% in 4b, 1% in `BF16`!)
87. `Mixed-entropy` routing (incompressible tiles stored raw!)
88. `Watermark` parity bit for detecting silent timing failures
89. `Self-checking` dual-modular checksum on overclocked `FCLK0`
90. `Information bottleneck` layerwise compression-accuracy tradeoff
91. `Minimum Description Length (MDL)` pruning criterion
92. `VC-dimension` sample complexity guide for tiny on-chip models
93. `Fisher information` diagonal sensitivity for bit allocation
94. `Per-token` entropy skipping in sequence models
95. `Quantized` gradient histograms for adaptive `SR` scaling
96. `Adaptive` Golomb parameter $k = \text{EMA}(\log_2 |x|)$
97. `Lossless` `BF16` exponent compression (`~4.5` vs `8.0` bits!)
98. `Two-stage` coarse-to-fine progressive weight loading over Ethernet
99. `Content-addressed` deduplication of repeated constant tiles
100. `Exact` Shannon source-coding bound audit per tensor

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round04_top20.py`
1. `[EXACT]` Shannon entropy $H(X)$ bound of `E8M0` exponents
2. `[EXACT]` Canonical Huffman coding vs Shannon bound
3. `[EXACT]` `Golomb-Rice` ($k=2,3$) lossless Laplacian residual coding
4. `[EXACT]` `ZigZag` signed-to-unsigned bijection (`1,000/1,000`)
5. `[EXACT]` `Elias Gamma` code roundtrip (`500/500`)
6. `[EXACT]` `Fibonacci` self-synchronizing code roundtrip (`500/500`)
7. `[EXACT]` `Zero-RLE` bitmap sparse `MXFP4` (`70%` sparsity)
8. `[EXACT]` `CSR` vs dense size crossover point
9. `[EXACT]` `LEB128` varint encode/decode roundtrip (`500/500`)
10. `[EXACT]` `Byte-plane` separation (`BF16` exp vs mant)
11. `[EXACT]` `Block-max` exponent differential coding (`e_i - e_{i-1}`)
12. `[APPROX]` `μ-law` (`μ=255`) audio companding SQNR gain vs uniform
13. `[APPROX]` `VQ` 16-centroid 4D codebook compression (`8×` smaller!)
14. `[APPROX]` `Outlier` side-table (`98%` 4b + `2%` `BF16` vs pure 4b)
15. `[EXACT]` `CRC-16/CCITT` DMA integrity check
16. `[EXACT]` `Hamming(7,4)` single-bit error correction (`100%` recovery!)
17. `[EXACT]` `Bloom filter` false-positive rate vs theoretical
18. `[EXACT]` `Gray-code` adjacent toggle count (`50%` lower!)
19. `[EXACT]` `Bus-invert` coding max bit-flips halved
20. `[EXACT]` `Kraft-McMillan` inequality verification for prefix codes
