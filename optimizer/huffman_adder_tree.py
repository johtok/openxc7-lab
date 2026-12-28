#!/usr/bin/env python3
"""
Huffman Variable-Arrival Adder Tree Balancer vs Linear / Balanced Binary Trees.
When partial sums arrive at uneven times (e.g. mixed DSP + fabric paths),
greedy Huffman merging (always add the 2 earliest-arriving operands) is
provably optimal for minimum final arrival time!
"""
from __future__ import annotations
import heapq


def linear_arrival(arrivals: list[float], add_d: float = 1.0) -> float:
    t = arrivals[0]
    for a in arrivals[1:]:
        t = max(t, a) + add_d
    return t


def balanced_arrival(arrivals: list[float], add_d: float = 1.0) -> float:
    cur = list(arrivals)
    while len(cur) > 1:
        nxt = []
        for i in range(0, len(cur), 2):
            if i + 1 < len(cur):
                nxt.append(max(cur[i], cur[i + 1]) + add_d)
            else:
                nxt.append(cur[i])
        cur = nxt
    return cur[0]


def huffman_arrival(arrivals: list[float], add_d: float = 1.0) -> float:
    pq = list(arrivals)
    heapq.heapify(pq)
    while len(pq) > 1:
        a = heapq.heappop(pq)
        b = heapq.heappop(pq)
        heapq.heappush(pq, max(a, b) + add_d)
    return pq[0]


def main() -> None:
    # Realistic 8-operand mixed DSP (3.0 ns) + fabric (0.5..1.5 ns) partial sums
    arr = [0.5, 0.6, 0.8, 1.0, 1.2, 1.5, 2.8, 3.0]
    t_lin = linear_arrival(arr)
    t_bal = balanced_arrival(arr)
    t_huf = huffman_arrival(arr)
    print("=== Huffman Variable-Arrival Adder Tree (8 mixed-latency operands, d_add=1.0ns) ===")
    print(f"  Arrivals (ns)     : {arr}")
    print(f"  Linear chain      : {t_lin:.2f} ns")
    print(f"  Balanced binary   : {t_bal:.2f} ns")
    print(f"  Huffman optimal   : {t_huf:.2f} ns  (-{(1 - t_huf/t_lin)*100:.1f}% vs linear, -{(1 - t_huf/t_bal)*100:.1f}% vs balanced!)")


if __name__ == "__main__":
    main()
