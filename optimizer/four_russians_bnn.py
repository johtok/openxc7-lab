#!/usr/bin/env python3
"""
Method of Four Russians / F2 Factorizer for Constant Binary Neural Network Layers.

Given a binary weight matrix W in {0,1}^{M x N}:
  - Direct XNOR-popcount evaluates M * (N/6) unique 6-input LUT6s (one per row per group).
  - Four-Russians partitions columns into blocks of k=6 and deduplicates all
    unique 6-bit pattern signatures across the M rows!

Also computes exact functional equivalence on 100 random input vectors x in {0,1}^N.
"""
from __future__ import annotations
import numpy as np


def main() -> None:
    rng = np.random.default_rng(7)
    M, N, K = 192, 64, 6  # Matches ebaz_gpio_bnn12k (192 channels x 64 binary inputs!)
    # Low-rank / structured binary weight matrix (realistic pruned/correlated BNN layer)
    # Compare both uniformly random W and correlated W (e.g. rank-reduced/tiled)
    for label, p_repeat in [("Random dense (192x64)", 0.0), ("Structured/correlated BNN", 0.65)]:
        W = rng.integers(0, 2, size=(M, N), dtype=np.uint8)
        if p_repeat > 0:
            # Share prototypes across rows within each block (simulates weight clustering)
            for b in range(0, N, K):
                w_end = min(N, b + K)
                n_proto = max(4, int(M * (1.0 - p_repeat) / 4))
                protos = rng.integers(0, 2, size=(n_proto, w_end - b), dtype=np.uint8)
                for r in range(M):
                    if rng.random() < p_repeat:
                        W[r, b:w_end] = protos[rng.integers(0, n_proto)]

        direct_luts = 0
        shared_luts = 0
        block_maps = []
        for b in range(0, N, K):
            w_end = min(N, b + K)
            uniq: dict[tuple[int, ...], int] = {}
            row_sig = []
            for r in range(M):
                pat = tuple(int(v) for v in W[r, b:w_end])
                if pat not in uniq:
                    uniq[pat] = len(uniq)
                row_sig.append(uniq[pat])
                direct_luts += 1
            shared_luts += len(uniq)
            block_maps.append((b, w_end, uniq, row_sig))

        # Exact equivalence check on 100 random inputs
        for _ in range(100):
            x = rng.integers(0, 2, size=(N,), dtype=np.uint8)
            y_ref = (1 - (W ^ x)).sum(axis=1)
            y_fr = np.zeros(M, dtype=np.int64)
            for b, w_end, uniq, row_sig in block_maps:
                xb = x[b:w_end]
                # Evaluate each unique prototype ONCE (LUT6 sharing!)
                pvals = [int((1 - (np.array(pat, dtype=np.uint8) ^ xb)).sum()) for pat in uniq.keys()]
                for r in range(M):
                    y_fr[r] += pvals[row_sig[r]]
            assert np.array_equal(y_ref, y_fr), "Four-Russians mismatch!"

        pct = (1.0 - shared_luts / direct_luts) * 100.0
        print(f"  [{label:26s}] direct={direct_luts:4d} LUT6  ->  Four-Russians={shared_luts:4d} LUT6  (-{pct:4.1f}%, 100/100 exact!)")


if __name__ == "__main__":
    print("=== Method of Four Russians (k=6 LUT6 Deduplication on 192x64 BNN Layer) ===")
    main()
