#!/usr/bin/env python3
"""
Horizon 1 Z3 bit-vector SMT proofs:
  1. pack3_u4xtern_pacc (3 lanes, k=10, T<=34): UINT4 activation x ternary weight {-1,0,+1}
     -> 3x 4-bit MACs per DSP48E1 = 240 INT4-activation MACs/cycle on XC7Z010!
     Wait: check A[24] invariant: 2*10 + 4 = 24 <= 24 (EXACTLY fits unsigned A[23:0] with A[24]==0!).
  2. pack2_u4xs4_signed_readout_equiv: verify exactness of carry-in absorption when two
     signed lanes are summed (r0 + r1 == P[16:0] + P[33:17] + P[16] with 18b result).
"""
import time
from z3 import BitVec, Extract, SignExt, ZeroExt, Solver, Or, And, unsat


def prove(name: str, formula):
    s = Solver()
    s.add(formula)
    t0 = time.monotonic()
    res = s.check()
    dt = (time.monotonic() - t0) * 1000
    status = "PROVEN (UNSAT)" if res == unsat else f"COUNTEREXAMPLE ({res})"
    print(f"  [{status:14s}] {name:58s} ({dt:6.1f} ms)")
    if res != unsat:
        print("    model:", s.model())
    return res == unsat


def main():
    ok = True
    print("=== Horizon 1 Z3 Bit-Vector SMT Proofs ===")

    # 1. Ternary weight {-1, 0, +1} x UINT4 activation [0, 15], 3 lanes, k=10
    #    A[23:0] = {a2[3:0], 6'b0, a1[3:0], 6'b0, a0[3:0]} -> A[24] = 0!
    #    Max |a_i * b| = 15 * 1 = 15. Signed k=10 range: [-510, +510]. T_max = 510 // 15 = 34!
    k, max_abs = 10, 15
    a0, a1, a2 = [BitVec(n, 4) for n in ("t_a0", "t_a1", "t_a2")]
    bt = BitVec("t_b", 2)  # signed 2-bit restricted to {-1, 0, +1} (exclude -2 = 0b10)
    q0, q1, q2 = [BitVec(n, k) for n in ("t_q0", "t_q1", "t_q2")]
    p_prev = SignExt(48 - k, q0) + (SignExt(48 - k, q1) << k) + (SignExt(48 - k, q2) << (2 * k))
    dsp_a = (ZeroExt(25 - 4, a2) << (2 * k)) | (ZeroExt(25 - 4, a1) << k) | ZeroExt(25 - 4, a0)
    dsp_b = SignExt(18 - 2, bt)
    p_next = p_prev + SignExt(48 - 43, Extract(42, 0, SignExt(43 - 25, dsp_a) * SignExt(43 - 18, dsp_b)))
    lo, hi = -(1 << (k - 1)) + 1 + max_abs, (1 << (k - 1)) - 1 - max_abs
    s_pre = And(bt != -2, q0 >= lo, q0 <= hi, q1 >= lo, q1 <= hi, q2 >= lo, q2 <= hi)
    r0 = q0 + SignExt(k - 6, ZeroExt(2, a0) * SignExt(4, bt))
    r1 = q1 + SignExt(k - 6, ZeroExt(2, a1) * SignExt(4, bt))
    r2 = q2 + SignExt(k - 6, ZeroExt(2, a2) * SignExt(4, bt))
    rec0 = Extract(k - 1, 0, p_next)
    rec1 = Extract(2 * k - 1, k, p_next) + ZeroExt(k - 1, Extract(k - 1, k - 1, p_next))
    rec2 = Extract(3 * k - 1, 2 * k, p_next) + ZeroExt(k - 1, Extract(2 * k - 1, 2 * k - 1, p_next))
    ok &= prove(
        "pack3_u4xtern_pacc borrow-corr (k=10, T<=34, A[24]==0)",
        And(s_pre, Or(rec0 != r0, rec1 != r1, rec2 != r2)),
    )

    # 2. Borrow-absorption identity for summing two signed k=17 lanes:
    #    Instead of (lane1_corr = P[33:17] + P[16]) followed by (lane0 + lane1_corr),
    #    compute SignExt(1, P[16:0]) + SignExt(1, P[33:17]) + ZeroExt(17, P[16])
    #    -> saves an entire 17-bit adder stage when lanes are reduced!
    k = 17
    q0, q1 = BitVec("s_q0", k), BitVec("s_q1", k)
    p = SignExt(48 - k, q0) + (SignExt(48 - k, q1) << k)
    exact_sum = SignExt(1, q0) + SignExt(1, q1)
    fused_sum = SignExt(1, Extract(k - 1, 0, p)) + SignExt(1, Extract(2 * k - 1, k, p)) + ZeroExt(k, Extract(k - 1, k - 1, p))
    lo, hi = -(1 << (k - 1)) + 1, (1 << (k - 1)) - 1
    ok &= prove(
        "pack2_u4xs4 fused lane-sum carry-in absorption (k=17)",
        And(q0 >= lo, q0 <= hi, q1 >= lo, q1 <= hi, exact_sum != fused_sum),
    )

    if not ok:
        raise SystemExit(1)
    print("ALL HORIZON 1 Z3 PROOFS PASSED (UNSAT)!")


if __name__ == "__main__":
    main()
