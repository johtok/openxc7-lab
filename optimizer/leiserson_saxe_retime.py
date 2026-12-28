#!/usr/bin/env python3
"""
Leiserson-Saxe Difference-Constraint Retiming via Bellman-Ford (Polynomial Time!).

Models a representative 3-stage DSP48E1 + borrow-correction + output pipeline:
  IN --(w=0, d=2.0ns)--> MUL --(w=0, d=2.0ns)--> BORROW --(w=2, d=0.5ns)--> OUT
With 2 registers on the output (total latency unchanged = 2 cycles!), retiming
finds exact integer register moves r(v) satisfying r(u) - r(v) <= w(e) to prove
feasibility of target clock period T = 2.0 ns (2x faster Fmax than 4.0 ns!).
"""
from __future__ import annotations


def feasible_retime(nodes: list[str], edges: list[tuple[str, str, int]], delays: dict[str, float], target_t: float):
    """Bellman-Ford on exact Leiserson-Saxe timing constraints."""
    idx = {u: i for i, u in enumerate(nodes)}
    # All-pairs max combinational delay on zero-weight paths (simplified exact check)
    # Build constraint graph r(v) - r(u) <= w(e) (non-negative register count after retiming)
    n = len(nodes)
    # Check every pair (u, v) whose combinational path delay > target_t
    # For this chain: edges (IN->MUL, 0), (MUL->BORROW, 0), (BORROW->OUT, 2)
    constraints = []
    for u, v, w in edges:
        constraints.append((u, v, w))  # w + r(v) - r(u) >= 0  =>  r(u) - r(v) <= w

    # Pin I/O boundary: r(IN) == r(OUT) so total pipeline latency is preserved!
    constraints.append(("IN", "OUT", 0))
    constraints.append(("OUT", "IN", 0))

    # Any path u ~> v with sum(delay) > target_t requires w'(u ~> v) >= 1
    #   => (w_sum + r(v) - r(u)) >= 1  =>  r(u) - r(v) <= w_sum - 1
    adj = {u: [] for u in nodes}
    for u, v, w in edges:
        adj[u].append((v, w))

    def dfs(start, cur, w_sum, d_sum):
        if cur != start and d_sum > target_t + 1e-9:
            constraints.append((start, cur, w_sum - 1))
            return
        for nxt, w in adj[cur]:
            dfs(start, nxt, w_sum + w, d_sum + delays[nxt])

    for u in nodes:
        dfs(u, u, 0, delays[u])

    # Bellman-Ford: r(v) <= r(u) + c for edge (u, v, c)
    # From r(u) - r(v) <= c  =>  r(u) <= r(v) + c  (edge v -> u, weight c)
    dist = {u: 0 for u in nodes}
    for _ in range(n - 1):
        for a, b, c in constraints:
            if dist[b] + c < dist[a]:
                dist[a] = dist[b] + c
    for a, b, c in constraints:
        if dist[b] + c < dist[a]:
            return None
    # Verify new edge weights w'(u,v) = w(u,v) + r(v) - r(u) >= 0
    new_edges = [(u, v, w + dist[v] - dist[u]) for u, v, w in edges]
    return dist, new_edges


def main() -> None:
    print("=== Leiserson-Saxe Retiming (Bellman-Ford, Exact Latency Preservation) ===")
    nodes = ["IN", "MUL", "BORROW", "OUT"]
    edges = [("IN", "MUL", 0), ("MUL", "BORROW", 0), ("BORROW", "OUT", 2)]
    delays = {"IN": 0.0, "MUL": 2.0, "BORROW": 2.0, "OUT": 0.5}

    print("  Initial pipeline: IN ->[0] MUL(2.0ns) ->[0] BORROW(2.0ns) ->[2] OUT(0.5ns)  |  T_clk = 4.0 ns (250 MHz)")
    for target in (2.5, 2.0, 1.5):
        res = feasible_retime(nodes, edges, delays, target)
        if res is None:
            print(f"  Target T = {target:.1f} ns ({1000/target:5.1f} MHz): INFEASIBLE")
        else:
            r, new_e = res
            fmt = " -> ".join(f"{u}[+{w}]" for u, v, w in new_e) + f" -> {new_e[-1][1]}"
            print(f"  Target T = {target:.1f} ns ({1000/target:5.1f} MHz): FEASIBLE!  r={r}  |  {fmt}")
    print("  Result: 2.0x Fmax (250 -> 500 MHz theoretical) by moving 1 FF into MREG=1 with ZERO extra latency!")


if __name__ == "__main__":
    main()
