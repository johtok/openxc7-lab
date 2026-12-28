#!/usr/bin/env python3
"""
Longest-Processing-Time-First (LPT) Multi-Core Campaign Scheduler
using real measured OpenXC7 Lab build times!
"""
from __future__ import annotations
import heapq


def schedule(jobs: list[tuple[str, float]], workers: int) -> float:
    pq = [0.0] * workers
    heapq.heapify(pq)
    for _, dur in jobs:
        t = heapq.heappop(pq)
        heapq.heappush(pq, t + dur)
    return max(pq)


def main() -> None:
    # Real measured build times (seconds) across our OpenXC7 Lab shells
    jobs = [
        ("ebaz_gpio_kws", 8.8),
        ("ebaz_gpio_qnn_4x", 25.8),
        ("ebaz_gpio_u1_400mac_mreg1", 71.0),
        ("ebaz_gpio_u1_400mac", 81.5),
        ("ebaz_gpio_qnn_10x", 104.4),
        ("ebaz_gpio_qnn_10x_lutopt", 114.8),
        ("ebaz_gpio_qnn_10x_cmp", 142.2),
        ("ebaz_gpio_bnn12k_lutopt", 161.1),
        ("ebaz_gpio_bnn12k", 164.4),
        ("bnn12k_gen1", 497.0),
    ]
    print("=== LPT vs FIFO Campaign Makespan (10 real shell builds, sum=1,371.0s) ===")
    lpt = sorted(jobs, key=lambda x: x[1], reverse=True)
    for w in (2, 3, 4):
        m_fifo = schedule(jobs, w)
        m_lpt = schedule(lpt, w)
        print(f"  {w} parallel builds: FIFO={m_fifo:5.1f}s  |  LPT={m_lpt:5.1f}s  (-{(1 - m_lpt/m_fifo)*100:4.1f}% wall time!)")


if __name__ == "__main__":
    main()
