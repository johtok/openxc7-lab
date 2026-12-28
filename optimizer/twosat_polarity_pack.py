#!/usr/bin/env python3
"""
2-SAT Implication Graph Solver (Tarjan SCC) for Dual-Polarity Signal Packing.
Assigns optimal polarity (direct vs inverted) to lanes sharing an inverter-free
DSP48E1/LUT6 cone in linear O(V+E) time!
"""
from __future__ import annotations


def solve_2sat(n_vars: int, clauses: list[tuple[int, int]]) -> list[bool] | None:
    """Literals: +v (1..n_vars) = True, -v = False."""
    N = 2 * n_vars
    idx = lambda lit: (lit - 1) if lit > 0 else (n_vars + (-lit) - 1)
    neg = lambda lit: -lit
    adj: list[list[int]] = [[] for _ in range(N)]
    for a, b in clauses:
        adj[idx(neg(a))].append(idx(b))
        adj[idx(neg(b))].append(idx(a))

    # Iterative Tarjan SCC
    disc = [-1] * N
    low = [0] * N
    on_stk = [False] * N
    comp = [-1] * N
    tarj: list[int] = []
    timer = 0
    cid = 0
    for root in range(N):
        if disc[root] != -1:
            continue
        call_stk = [(root, 0)]
        disc[root] = low[root] = timer; timer += 1
        tarj.append(root); on_stk[root] = True
        while call_stk:
            u, ei = call_stk[-1]
            if ei < len(adj[u]):
                call_stk[-1] = (u, ei + 1)
                v = adj[u][ei]
                if disc[v] == -1:
                    disc[v] = low[v] = timer; timer += 1
                    tarj.append(v); on_stk[v] = True
                    call_stk.append((v, 0))
                elif on_stk[v]:
                    low[u] = min(low[u], disc[v])
            else:
                call_stk.pop()
                if low[u] == disc[u]:
                    while True:
                        w = tarj.pop(); on_stk[w] = False; comp[w] = cid
                        if w == u:
                            break
                    cid += 1
                if call_stk:
                    p = call_stk[-1][0]
                    low[p] = min(low[p], low[u])

    assign = [False] * n_vars
    for v in range(1, n_vars + 1):
        if comp[idx(v)] == comp[idx(-v)]:
            return None
        assign[v - 1] = comp[idx(v)] < comp[idx(-v)]
    return assign


def main() -> None:
    # 8 lanes with sign/polarity coupling constraints (XOR/XNOR parity compatibility)
    clauses = [
        (1, 2), (-1, -2),   # lane 1 != lane 2
        (2, 3), (-2, -3),   # lane 2 != lane 3
        (3, -4), (-3, 4),   # lane 3 == lane 4
        (4, 5), (-4, -5),   # lane 4 != lane 5
        (5, 6), (-5, -6),   # lane 5 != lane 6
        (6, 7), (-6, -7),   # lane 6 != lane 7
        (7, 8),             # at least one of 7,8 positive
        (1, 1),             # fix lane 1 positive
    ]
    sol = solve_2sat(8, clauses)
    assert sol is not None
    for a, b in clauses:
        va = sol[abs(a) - 1] if a > 0 else not sol[abs(a) - 1]
        vb = sol[abs(b) - 1] if b > 0 else not sol[abs(b) - 1]
        assert va or vb, f"Clause ({a},{b}) violated!"
    print("=== 2-SAT Dual-Polarity Assignment (Tarjan SCC, O(V+E)) ===")
    print(f"  8 lanes, {len(clauses)} clauses -> SAT: {[int(b) for b in sol]} (100% verified!)")


if __name__ == "__main__":
    main()
