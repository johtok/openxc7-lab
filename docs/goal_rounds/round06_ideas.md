# Goal Round 6 — Graph Theory, Spectral Methods & Physical Placement (100 Ideas -> Top 20)

1. Fiedler-vector spectral bisection of netlists (`2`-way cut)
2. Multi-way spectral clustering (`k=4` quadrant floorplanning)
3. Normalized Laplacian $L_{sym} = I - D^{-1/2} A D^{-1/2}$ embedding
4. Random-walk Laplacian $L_{rw} = I - D^{-1} A$ clustering
5. Zhou hypergraph Laplacian clique/star expansion
6. `hMETIS`-style multilevel coarsening + FM refinement
7. Fiduccia-Mattheyses (`FM`) linear-time bucket-gain partitioning
8. Kernighan-Lin (`KL`) pairwise swap cut minimization
9. Reverse Cuthill-McKee (`RCM`) bandwidth reduction of netlist matrix
10. Sloan reordering minimizing wavefront/profile
11. Nested Dissection recursive separator placement
12. `Tarjan` strongly connected components (combinational loop detection!)
13. `Tarjan` bridges & articulation points (critical cut-nets!)
14. `Kahn`'s topological sort for levelized STA timing sweeps
15. `Dijkstra` shortest path for timing-driven routing estimation
16. `A*` heuristic Manhattan-distance maze router
17. `PathFinder` negotiated congestion routing with history cost
18. `Floyd-Warshall` all-pairs shortest path for small tile fabrics
19. `Prim` / `Kruskal` Minimum Spanning Tree (`MST`) fanout wirelength lower bound
20. `Steiner` rectilinear MST (`RSMT`) exact HPWL approximation
21. `Max-Flow Min-Cut` (`Dinic`/`Edmonds-Karp`) routing bottleneck capacity
22. `Bipartite matching` (`Hopcroft-Karp`) BEL/site legalization
23. `Hungarian` algorithm minimum-cost cell-to-slot assignment
24. `Graph coloring` (Welsh-Powell) conflict-free BRAM bank scheduling
25. `DSATUR` saturation-degree coloring for register allocation
26. `Interval graph` coloring for linear-scan FIFO lifetime packing
27. `Chordal` graph perfect elimination ordering for sparse Cholesky
28. `Dominator tree` (Lengauer-Tarjan) fanout cone sharing
29. `Perron-Frobenius` eigenvector centrality for auto-cloning targets!
30. `PageRank` damping centrality for high-impact routing nets
31. `Betweenness centrality` identifying cross-die choke points
32. `Ollivier-Ricci` discrete curvature for congestion hotspot detection
33. `Forman-Ricci` fast combinatorial edge curvature
34. `Cheeger` constant conductance lower bound on cut width
35. `Algebraic connectivity` $\lambda_2$ tracking placement routability
36. `Effective resistance` $R_{ij} = (e_i-e_j)^T L^+ (e_i-e_j)$ spectral sparsification
37. `Spielman-Srivastava` resistance-weighted edge sampling
38. `Spectral sparsifier` preserving quadratic form $x^T L x$
39. `Graph Fourier Transform (GFT)` low-pass filtering of placement noise
40. `Wavelet` graph filtering for multi-scale congestion heatmaps
41. `Hilbert` space-filling curve 2D→1D locality-preserving map
42. `Morton` Z-order curve recursive quadrant ordering
43. `Peano` base-3 space-filling curve for ternary tiles
44. `KD-tree` spatial nearest-neighbor search in cell legalization
45. `Quadtree` adaptive congestion density partitioning
46. `R-tree` bounding-box overlap queries for macro placement
47. `Voronoi` / Delaunay triangulation neighborhood graph
48. `Force-directed` (`Fruchterman-Reingold`) analytical placement
49. `Bound2Bound` (`B2B`) net model for quadratic global placement
50. `Log-Sum-Exp (LSE)` smooth differentiable HPWL objective
51. `Weighted-Average (WA)` smooth wirelength gradient
52. `Conjugate Gradient` quadratic wirelength solver
53. `Nesterov` ePlace electrostatic density repulsion
54. `Simulated Annealing` move scheduler (`VPR`-style)
55. `Tabu Search` avoiding local minima in placement swaps
56. `Genetic` crossover of placement chromosome blocks
57. `Multi-commodity flow` concurrent multi-net congestion routing
58. `Shortest-path tree` (`SPT`) clock skew balancing
59. `Deferred-Merge Embedding (DME)` zero-skew clock tree synthesis
60. `Elmore delay` RC tree timing approximation in router
61. `Slew-rate` propagation along high-fanout nets
62. `Static Timing Analysis (STA)` longest-path DAG DP
63. `Criticality` slack exponent $(1 - \text{slack}/D)^\alpha$ weighting
64. `Multi-corner` worst-case timing envelope analysis
65. `Pessimism removal` (`CPPR`) common clock-path credit
66. `Buffer insertion` (`van Ginneken` DP) optimal repeater spacing
67. `Fanout tree` balanced $k$-ary replication (`qclone` generalization!)
68. `Pipeline retiming` (`Leiserson-Saxe`) minimum-period edge weights
69. `Min-area retiming` linear program minimizing FF count
70. `Cycle-ratio` Howard's algorithm for optimal clocked loop period
71. `Feedback arc set` minimum register cuts to break cyclic graphs
72. `Treewidth` dynamic programming for exact LUT decomposition
73. `Independent set` maximal packing of mutually non-conflicting cells
74. `Clique cover` resource sharing of time-multiplexed DSPs
75. `Vertex cover` minimum guard-register insertion
76. `Edge cover` pairing LUT5 functions into dual-output `LUT6_2`
77. `Eulerian` tour minimizing bus switch transitions
78. `Hamiltonian` approximate TSP ordering of scan chains
79. `Bin packing` (`FFD`) fitting layers into `RAMB36E1`/`DSP48E1` bins
80. `Knapsack` DP / `MILP` whole-chip precision assignment
81. `Job-shop` scheduling across `LUT` + `DSP` + `HP0` engines
82. `Critical-path method (CPM)` identifying schedule bottleneck layer
83. `PERT` probabilistic timing slack distribution
84. `MinHash` Jaccard netlist similarity caching builds
85. `Weisfeiler-Lehman (WL)` graph isomorphism kernel for IP reuse
86. `Spectral distance` comparing routed congestion signatures
87. `Louvain` modularity community detection for hierarchical P&R
88. `Leiden` well-connected community refinement
89. `Label propagation` ultra-fast linear-time netlist clustering
90. `Spectral clustering` of ONNX compute graphs across 4× `EBAZ4205`
91. `Graph neural network` message-passing congestion predictor
92. `Isoperimetric` perimeter-to-area ratio for `pblock` shapes
93. `Manhattan` metric `L1` ball packing for macro spacing
94. `Chebyshev` metric `L∞` clock-region radius bounding
95. `Convex hull` bounding-box wirelength sensitivity
96. `Signed graph` balance theory for complementary logic placement
97. `Hypergraph dual` net-as-node clustering for high-fanout nets
98. `Spanning-tree` loop basis for Kirchhoff voltage/timing constraints
99. `Effective-conductance` clustering preserving timing slack
100. `Submodular` greedy maximization of timing-critical clone placement

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round06_top20.py`
1. `[EXACT]` Fiedler-vector spectral bisection (`−cut` vs random)
2. `[EXACT]` Normalized Laplacian $L_{sym}$ eigenvalue spectrum ($\lambda_1=0, \lambda_2>0$)
3. `[EXACT]` `RCM` bandwidth reduction of sparse adjacency
4. `[EXACT]` `Tarjan` SCC combinational loop detector (`0` loops vs cycle caught!)
5. `[EXACT]` `Tarjan` bridges detector (exact critical cut-edges)
6. `[EXACT]` `Kahn` topological sort + DAG longest-path STA
7. `[EXACT]` `Dijkstra` shortest path routing cost
8. `[EXACT]` `Prim` MST total wirelength lower bound
9. `[EXACT]` `Dinic`/`Edmonds-Karp` max-flow min-cut theorem verification
10. `[EXACT]` `Welsh-Powell` graph coloring (conflict-free BRAM banks!)
11. `[EXACT]` `Perron-Frobenius` eigenvector centrality ranking
12. `[EXACT]` `PageRank` convergence (`sum == 1.0`)
13. `[EXACT]` `Effective resistance` sum = $n - 1$ (Foster's Theorem!)
14. `[EXACT]` `Hilbert` vs row-major 2D locality jump distance
15. `[EXACT]` `Morton` Z-order encode/decode bijection (`256/256`)
16. `[EXACT]` `Leiserson-Saxe` feasible retiming constraint check
17. `[EXACT]` `FFD` bin packing of layers into `DSP48E1` / `BRAM` bins
18. `[EXACT]` `MinHash` Jaccard similarity estimator accuracy
19. `[EXACT]` `Elmore` delay RC tree monotonicity
20. `[EXACT]` `Cheeger` inequality $\lambda_2 / 2 \le h(G) \le \sqrt{2 \lambda_2}$
