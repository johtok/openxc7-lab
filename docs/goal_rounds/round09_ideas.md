# Goal Round 9 — Streaming Dataflow, Queueing Theory & Zynq `PS7` Systems (100 Ideas -> Top 20)

1. Little's Law $L = \lambda W$ optimal `AR` queue depth
2. Kingman's `G/G/1` queue wait-time approximation for burst jitter
3. Jackson network multi-stage pipeline throughput bound
4. Roofline model $P = \min(P_{peak}, I \cdot BW)$ per layer
5. Operational intensity ($OP/B$) raising via tile reuse
6. Multi-port `S_AXI_HP0..3` round-robin striping
7. `ARLEN=15` (`128B`) max AXI3 burst amortization
8. `4 KiB` AXI burst-boundary splitter (protocol compliance!)
9. Double-buffered ping-pong `BRAM` DMA overlap
10. Triple-buffered queue hiding both read & write latency
11. `S_AXI_ACP` L2-coherent small-descriptor fetch
12. `OCM` (`256 KB`) scratchpad placement for LSTM state
13. Scatter-gather linked-list DMA descriptor engine
14. Zero-copy `dma_alloc_coherent` ring buffer (`fpga_dma.ko`)
15. `CONFIG_CMA` contiguous page pool sizing (`32 MiB`)
16. `IRQ`-driven completion replacing spin-polling
17. `poll()`/`epoll()` eventfd userspace wakeup
18. `mmap` uncached vs write-combine DMA buffer flags
19. `dmb sy` / `__sync_synchronize()` ARMv7 barrier ordering
20. Cache-line `64B` alignment preventing false sharing
21. `SCHED_FIFO` real-time pinning on core 1 (`taskset -c 1`)
22. `io_uring` asynchronous descriptor submission ring
23. `Lock-free SPSC` ring buffer (head/tail atomic indices)
24. `Credit-based` elastic backpressure between tiles
25. `Valid-ready` skid buffer breaking combinational `READY` paths!
26. `Token-bucket` rate limiter for thermal/power stability
27. `Lyapunov` drift-plus-penalty dynamic QoS scheduling
28. `EDF` (Earliest Deadline First) multi-model arbitration
29. `WFQ` (Weighted Fair Queueing) across concurrent tasks
30. `LPT` (Longest Processing Time) parallel job balancing
31. `SPT` (Shortest Processing Time) minimizing mean latency
32. `Critical-ratio` dynamic priority in mixed inference batches
33. `Work-stealing` queue across dual-fabric `LUT` + `DSP`
34. `Dataflow` Kahn Process Network (`KPN`) deadlock freedom
35. `Synchronous Dataflow (SDF)` static periodic schedule
36. `Cyclo-Static Dataflow (CSDF)` phased DMA/compute rates
37. `Latency-Insensitive Design (LID)` relay stations on long hops
38. `Pipelined` `II=1` loop initiation interval scheduling
39. `Modulo` resource-constrained scheduling table
40. `Loop tiling` maximizing `BRAM` residency
41. `Loop interchange` converting strided reads to unit-stride
42. `Loop fusion` keeping intermediate tensors on-chip
43. `Loop unrolling` matching `DSP48E1`/`LUT6` width
44. `Software pipelining` prologue/kernel/epilogue overlap
45. `Prefetch` distance $d = \lceil L_{mem} / II \rceil$
46. `Banked` `BRAM` interleaving eliminating stall cycles
47. `Write-combining` burst coalescing for gradient updates
48. `Read-modify-write` hazard forwarding in accumulators
49. `Bypass` forwarding network eliminating RAW bubbles
50. `Store-to-load` forwarding buffer for stateful RNNs
51. `Streaming` tensor reshape via address permutation (0 copy!)
52. `Streaming` zero-padding generator (`if r<0 || r>=H -> 0`)
53. `Streaming` stride-2 downsampling dropping odd outputs
54. `Streaming` im2col line-buffer generator (`SRLC32E`)
55. `Streaming` transposed-conv zero-insertion scheduler
56. `Packetized` `AXI4-Stream` `TLAST` frame delimiting
57. `Keep-mask` (`TKEEP`) partial last-beat handling
58. `Deterministic` cycle counter per pipeline stage
59. `Histogram` latency profiler (`p50/p95/p99/p99.9`)
60. `Backpressure` stall-cycle breakdown counter
61. `Bus-utilization` beat/cycle efficiency monitor
62. `Power-gating` idle tile clock-enable shutoff
63. `Dynamic` `FCLK0` DVFS scaling on bursty arrivals
64. `Thermal` closed-loop throttling policy
65. `Watchdog` hardware auto-recovery (`15s` WDT)
66. `Checkpointed` layer-boundary replay checksums
67. `Idempotent` DMA restart on transient bus error
68. `AXI` `BRESP`/`RRESP` sticky error latch
69. `Partial` bitstream caching in DDR3 (`33 ms` swap!)
70. `Configfs` DT overlay hot-loading on `Linux 6.12`
71. `kexec` fast kernel swap in RAM
72. `Raw UDP` / `AF_PACKET` low-latency board-to-board framing
73. `Zero-copy` `splice`/`sendfile` telemetry export
74. `Ring-buffer` trace logger in `tmpfs` (zero SD wear!)
75. `Dual-Ethernet` (host control + cluster ring)
76. `Coarse-to-fine` progressive streaming inference
77. `Dynamic` batching timeout trade-off (`max_batch`, `max_wait`)
78. `Speculative` prefetch of next probable exit branch
79. `Pipeline` bubble collapsing on variable-length sequences
80. `Zero-copy` weight sharing between concurrent workers
81. `Pinned` DMA pool avoiding page-table walk overhead
82. `Contiguous` tensor packing eliminating scatter holes
83. `Page-aligned` `4 KiB` descriptor tables
84. `Out-of-order` `RID` reordering buffer for multi-bank DDR3
85. `Weighted` round-robin arbitration (`HP0` weights vs `HP1` act)
86. `Amdahl's Law` serial-fraction audit before optimizing
87. `Gustafson's Law` scaled-speedup problem sizing
88. `USL` (Universal Scalability Law) contention/coherency fit
89. `Markov` chain steady-state buffer-full probability
90. `M/M/1` tail latency percentile formula
91. `Erlang-C` multi-worker queue probability
92. `Network calculus` deterministic worst-case latency bound
93. `Arrival curve` burst-smoothing shaper
94. `Token-ring` deadlock-free multi-board message passing
95. `Barrier` synchronization across 4× `EBAZ4205` nodes
96. `AllReduce` ring bandwidth optimality ($2(P-1)/P$)
97. `TreeReduce` low-latency small-tensor sync ($O(\log P)$)
98. `Overlap` gradient sync with backward pass compute
99. `Elastic` averaging across jittery Ethernet nodes
100. `End-to-end` reproducible `make bench` harness

## Top 20 Selected & Verified in `benchmarks/goal_rounds/round09_top20.py`
1–20: Exact queueing/roofline/scaling math anchored to our **live `EBAZ4205` `1,969.7 MiB/s` `HP0+HP1`**, **`1,494.9 MiB/s` `HP0`**, **`33.24 MiB/s` `GP0`**, and **`33 ms` reload** measurements!
