#!/usr/bin/env python3
"""
Little's Law & M/M/1 Queueing FIFO Sizer for PS7 M_AXI_GP0 -> PL BRAM Streaming.
Computes exact minimal power-of-2 RAMB18E1/RAMB36E1 depth for target utilization
and drop probability across our verified EBAZ4205 clock frequencies.
"""
from __future__ import annotations
import math


def main() -> None:
    print("=== Queueing / Little's Law FIFO Sizing (32-bit words, EBAZ4205 BRAM) ===")
    print(f"  {'Workload':18s} {'Fclk':>7s} {'rho':>5s} {'E[L]':>7s} {'P_drop<1e-6':>12s} {'BRAM primitive'}")
    print("  " + "-" * 72)
    for name, fclk, rho in [
        ("qnn_10x stream", 114.29, 0.50),
        ("qnn_10x burst",  114.29, 0.85),
        ("u1_400mac",      160.00, 0.90),
        ("u1_400mac peak", 160.00, 0.96),
        ("bnn12k burst",   114.29, 0.98),
    ]:
        # M/M/1: E[L] = rho / (1 - rho); P(L >= K) = rho^K < 1e-6 => K >= log(1e-6)/log(rho)
        el = rho / (1.0 - rho)
        k_req = math.ceil(math.log(1e-6) / math.log(rho))
        k_pow2 = 1 << max(9, math.ceil(math.log2(k_req)))
        bram = "1x RAMB18E1" if k_pow2 <= 512 else f"{k_pow2 // 1024}x RAMB36E1"
        print(f"  {name:18s} {fclk:6.2f}M {rho:5.2f} {el:7.1f} {k_req:7d} ({k_pow2:4d})  {bram}")


if __name__ == "__main__":
    main()
