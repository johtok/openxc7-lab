#!/usr/bin/env python3
"""
Exact 0/1 Knapsack DP Packer for XC7Z010's 80 DSP48E1 Budget.
Selects the maximum-throughput subset of candidate ML/DSP kernels that fits
within 80 DSP48E1 slices simultaneously!
"""
from __future__ import annotations


def main() -> None:
    CAP = 80
    # (name, dsp_cost, throughput_value_gops)
    items = [
        ("qnn_accel_1x",      8,   20),
        ("qnn_accel_4x",     32,   80),
        ("ml_dwconv3x3",      9,   26),
        ("ml_gru_gate",       2,    8),
        ("ml_goertzel_tone",  1,    5),
        ("cmul_3dsp_gauss",   3,   12),
        ("winograd_f2x2",    16,   52),
        ("u2_240mac_half",   40,   64),
        ("u1_400mac_half",   40,  100),
    ]
    dp = [0] * (CAP + 1)
    pick: list[list[int]] = [[] for _ in range(CAP + 1)]
    for i, (name, cost, val) in enumerate(items):
        for c in range(CAP, cost - 1, -1):
            if dp[c - cost] + val > dp[c]:
                dp[c] = dp[c - cost] + val
                pick[c] = pick[c - cost] + [i]

    best_c = max(range(CAP + 1), key=lambda c: dp[c])
    chosen = [items[i] for i in pick[best_c]]
    print(f"=== Exact 0/1 Knapsack DSP48E1 Packer (Budget = {CAP} DSP48E1) ===")
    for n, cost, val in chosen:
        print(f"  + {n:20s}  DSP={cost:2d}  value={val:3d} GOP/s")
    print(f"  TOTAL: DSP={best_c}/{CAP}  |  optimal value={dp[best_c]} GOP/s")


if __name__ == "__main__":
    main()
