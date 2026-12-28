#!/usr/bin/env python3
"""Formal bit-vector SMT equivalence proofs for OpenXC7 Lab Track A arithmetic rewrites.

Run via:
    uv run --with z3-solver python3 tests/smt_verify_passes.py
"""

from __future__ import annotations

import time
import z3


def prove(name: str, formula: z3.BoolRef) -> None:
    s = z3.Solver()
    s.set("timeout", 30_000)
    s.add(z3.Not(formula))
    t0 = time.monotonic()
    res = s.check()
    dt = (time.monotonic() - t0) * 1000.0
    if res == z3.unsat:
        print(f"[PROVEN ] {name:46s} ({dt:6.1f} ms)")
    elif res == z3.sat:
        print(f"[COUNTER] {name:46s} model={s.model()}")
        raise SystemExit(1)
    else:
        print(f"[UNKNOWN] {name:46s} ({dt:6.1f} ms)")
        raise SystemExit(2)


def main() -> int:
    # 1. Exact signed 8-bit factoring: (a0*b) + (a1*b) == (a0+a1)*b in 17-bit signed
    a0, a1, b = z3.BitVecs("a0 a1 b", 8)
    s8_17 = lambda x: z3.SignExt(9, x)
    gold_s = (s8_17(a0) * s8_17(b)) + (s8_17(a1) * s8_17(b))
    gate_s = (z3.SignExt(8, z3.SignExt(1, a0) + z3.SignExt(1, a1))) * s8_17(b)
    prove("factor_shared_mul signed 8->17b", gold_s == gate_s)

    # 2. Exact unsigned 8-bit factoring: (a0*b) + (a1*b) == (a0+a1)*b in 17-bit unsigned
    u8_17 = lambda x: z3.ZeroExt(9, x)
    gold_u = (u8_17(a0) * u8_17(b)) + (u8_17(a1) * u8_17(b))
    gate_u = (z3.ZeroExt(8, z3.ZeroExt(1, a0) + z3.ZeroExt(1, a1))) * u8_17(b)
    prove("factor_shared_mul unsigned 8->17b", gold_u == gate_u)

    # 3. Exact signed 2x-INT8 DSP48E1 packing (independent recovery of p0 and p1)
    a_pack = (z3.SignExt(17, a1) << 16) + z3.SignExt(17, a0)  # 25-bit signed
    prod = z3.SignExt(18, a_pack) * z3.SignExt(35, b)          # 43-bit signed
    p_lo = z3.Extract(15, 0, prod)
    sign_corr = z3.ZeroExt(15, z3.Extract(15, 15, prod))
    p_hi = z3.Extract(31, 16, prod) + sign_corr
    ref0 = z3.SignExt(8, a0) * z3.SignExt(8, b)
    ref1 = z3.SignExt(8, a1) * z3.SignExt(8, b)
    prove("pack2_8s DSP48E1 p0/p1 exact recovery", z3.And(p_lo == ref0, p_hi == ref1))

    # 4. Exact fused sign-correction for sum (eliminates p_hi 16-bit adders)
    fused_sum = (z3.SignExt(1, p_lo) + z3.SignExt(1, z3.Extract(31, 16, prod))) + z3.SignExt(1, sign_corr)
    ref_sum = z3.SignExt(1, ref0) + z3.SignExt(1, ref1)
    prove("pack2_8s fused P[15] sign-corr sum", fused_sum == ref_sum)

    # 5. Exact unsigned 2x-INT8 DSP48E1 packing (ZERO sign correction!)
    a_pack_u = (z3.ZeroExt(17, a1) << 16) + z3.ZeroExt(17, a0)
    prod_u = z3.ZeroExt(18, a_pack_u) * z3.ZeroExt(35, b)
    p0_u = z3.Extract(15, 0, prod_u)
    p1_u = z3.Extract(31, 16, prod_u)
    ref0_u = z3.ZeroExt(8, a0) * z3.ZeroExt(8, b)
    ref1_u = z3.ZeroExt(8, a1) * z3.ZeroExt(8, b)
    prove("pack2_8u DSP48E1 zero-corr recovery", z3.And(p0_u == ref0_u, p1_u == ref1_u))

    # 6. Inductive step for 2x-UINT4 DSP48E1 P=P+M (k=17, exact up to T_MAX=582!)
    u4_a0, u4_a1, u4_b = z3.BitVecs("u4_a0 u4_a1 u4_b", 4)
    acc0_i, acc1_i = z3.BitVecs("acc0_i acc1_i", 17)
    pre = z3.And(z3.ULE(acc0_i, 131071 - 225), z3.ULE(acc1_i, 131071 - 225))
    P_prev = (z3.ZeroExt(31, acc1_i) << 17) | z3.ZeroExt(31, acc0_i)
    A_u4 = (z3.ZeroExt(21, u4_a1) << 17) | z3.ZeroExt(21, u4_a0)
    P_next = P_prev + (z3.ZeroExt(23, A_u4) * z3.ZeroExt(44, u4_b))
    n0 = z3.Extract(16, 0, P_next)
    n1 = z3.Extract(33, 17, P_next)
    r0 = acc0_i + (z3.ZeroExt(13, u4_a0) * z3.ZeroExt(13, u4_b))
    r1 = acc1_i + (z3.ZeroExt(13, u4_a1) * z3.ZeroExt(13, u4_b))
    prove("pack2_u4_pacc P=P+M inductive step (k=17)", z3.Implies(pre, z3.And(n0 == r0, n1 == r1)))

    # 7. Inductive step for 3x-UINT2 DSP48E1 P=P+M (k=10, 240 MAC/cyc on XC7Z010!)
    u2_a0, u2_a1, u2_a2, u2_b = z3.BitVecs("u2_a0 u2_a1 u2_a2 u2_b", 2)
    q0, q1, q2 = z3.BitVecs("q0 q1 q2", 10)
    pre3 = z3.And(z3.ULE(q0, 1023 - 9), z3.ULE(q1, 1023 - 9), z3.ULE(q2, 1023 - 9))
    P3_prev = (z3.ZeroExt(38, q2) << 20) | (z3.ZeroExt(38, q1) << 10) | z3.ZeroExt(38, q0)
    A_u2 = (z3.ZeroExt(23, u2_a2) << 20) | (z3.ZeroExt(23, u2_a1) << 10) | z3.ZeroExt(23, u2_a0)
    P3_next = P3_prev + (z3.ZeroExt(23, A_u2) * z3.ZeroExt(46, u2_b))
    ok3 = z3.And(
        z3.Extract(9, 0, P3_next) == q0 + (z3.ZeroExt(8, u2_a0) * z3.ZeroExt(8, u2_b)),
        z3.Extract(19, 10, P3_next) == q1 + (z3.ZeroExt(8, u2_a1) * z3.ZeroExt(8, u2_b)),
        z3.Extract(29, 20, P3_next) == q2 + (z3.ZeroExt(8, u2_a2) * z3.ZeroExt(8, u2_b)),
    )
    prove("pack3_u2_pacc P=P+M inductive step (k=10)", z3.Implies(pre3, ok3))

    print("\nALL 7 FORMAL BIT-VECTOR SMT PROOFS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
