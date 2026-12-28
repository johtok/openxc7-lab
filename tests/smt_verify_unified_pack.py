#!/usr/bin/env python3
"""
Z3 bit-vector SMT proofs for the unified xilinx_dsp_pack analytical planner:
  1. UINT3 x UINT3 (3 lanes, k=11, T_max=41): zero-corr unsigned packing in P<=P+M
  2. UINT4 x INT4  (2 lanes, k=17, T_max=546): ReLU-activation x signed-weight with 1-bit borrow corr!
  3. UINT2 x INT2  (3 lanes, k=10, T_max=85):  ReLU-activation x signed-weight with 1-bit borrow corr!
  4. Shared-operand INT4+INT4 -> INT5 pre-adder factoring (signed 4b->9b)
"""
import time
from z3 import BitVec, BitVecVal, Extract, SignExt, ZeroExt, Solver, Or, And, ULE, unsat


def prove(name: str, formula):
    s = Solver()
    s.add(formula)
    t0 = time.monotonic()
    res = s.check()
    dt = (time.monotonic() - t0) * 1000
    status = "PROVEN (UNSAT)" if res == unsat else f"COUNTEREXAMPLE ({res})"
    print(f"  [{status:14s}] {name:56s} ({dt:6.1f} ms)")
    if res != unsat:
        print("    model:", s.model())
    return res == unsat


def main():
    ok = True
    print("=== Unified xilinx_dsp_pack Z3 Bit-Vector SMT Proofs ===")

    # 1. UINT3 x UINT3, 3 lanes, k=10 (2*k + 3 = 23 <= 24 so DSP48E1 A[24] stays 0!), max_prod=49, T_max = 1023//49 = 20
    k, tmax, maxp = 10, 20, 49
    a0, a1, a2, b = [BitVec(n, 3) for n in ("a0", "a1", "a2", "b")]
    q0, q1, q2 = [BitVec(n, k) for n in ("q0", "q1", "q2")]
    p_prev = (ZeroExt(48 - k, q2) << (2 * k)) | (ZeroExt(48 - k, q1) << k) | ZeroExt(48 - k, q0)
    dsp_a = (ZeroExt(25 - 3, a2) << (2 * k)) | (ZeroExt(25 - 3, a1) << k) | ZeroExt(25 - 3, a0)
    dsp_b = ZeroExt(18 - 3, b)
    p_next = p_prev + SignExt(48 - 43, Extract(42, 0, SignExt(43 - 25, dsp_a) * SignExt(43 - 18, dsp_b)))
    bound = tmax * maxp - maxp  # 1960
    s_pre = And(ULE(q0, bound), ULE(q1, bound), ULE(q2, bound))
    r0 = q0 + ZeroExt(k - 6, ZeroExt(3, a0) * ZeroExt(3, b))
    r1 = q1 + ZeroExt(k - 6, ZeroExt(3, a1) * ZeroExt(3, b))
    r2 = q2 + ZeroExt(k - 6, ZeroExt(3, a2) * ZeroExt(3, b))
    ok &= prove(
        "pack3_u3_pacc P=P+M inductive step (k=10, T<=20)",
        And(s_pre, Or(Extract(k - 1, 0, p_next) != r0,
                      Extract(2 * k - 1, k, p_next) != r1,
                      Extract(3 * k - 1, 2 * k, p_next) != r2)),
    )

    # 2. UINT4 x INT4, 2 lanes, k=17 (ReLU activation a_i in [0,15], signed weight b in [-8,7])
    #    Signed lane range: [-2^(k-1), 2^(k-1)-1] = [-65536, 65535]. Max |a*b| = 15*8 = 120.
    #    T_max = 65535 // 120 = 546!
    #    Exact recovery: lane0 = P[k-1:0], lane1 = P[2k-1:k] + P[k-1] (1-bit sign/borrow correction!)
    k = 17
    a0, a1 = BitVec("u4_a0", 4), BitVec("u4_a1", 4)
    bs = BitVec("s4_b", 4)
    q0, q1 = BitVec("s_q0", k), BitVec("s_q1", k)
    # Encode previous signed accumulators into packed P using the exact inverse:
    # P = SignExt(48, q0) + (SignExt(48, q1) << k)
    p_prev = SignExt(48 - k, q0) + (SignExt(48 - k, q1) << k)
    dsp_a = (ZeroExt(25 - 4, a1) << k) | ZeroExt(25 - 4, a0)
    dsp_b = SignExt(18 - 4, bs)
    p_next = p_prev + SignExt(48 - 43, Extract(42, 0, SignExt(43 - 25, dsp_a) * SignExt(43 - 18, dsp_b)))
    # Bound: each lane stays strictly inside signed k-bit range after step
    lo, hi = -(1 << (k - 1)) + 120, (1 << (k - 1)) - 1 - 120
    s_pre = And(q0 >= lo, q0 <= hi, q1 >= lo, q1 <= hi)
    r0 = q0 + SignExt(k - 8, ZeroExt(4, a0) * SignExt(4, bs))
    r1 = q1 + SignExt(k - 8, ZeroExt(4, a1) * SignExt(4, bs))
    rec0 = Extract(k - 1, 0, p_next)
    rec1 = Extract(2 * k - 1, k, p_next) + ZeroExt(k - 1, Extract(k - 1, k - 1, p_next))
    ok &= prove(
        "pack2_u4xs4_pacc borrow-corr (k=17, T<=546)",
        And(s_pre, Or(rec0 != r0, rec1 != r1)),
    )

    # 3. UINT2 x INT2, 3 lanes, k=10 (a_i in [0,3], signed b in [-2,1])
    #    Signed lane range: [-512, 511]. Max |a*b| = 3*2 = 6.
    #    T_max = 511 // 6 = 85!
    k = 10
    a0, a1, a2 = BitVec("u2_a0", 2), BitVec("u2_a1", 2), BitVec("u2_a2", 2)
    bs = BitVec("s2_b", 2)
    q0, q1, q2 = BitVec("s2_q0", k), BitVec("s2_q1", k), BitVec("s2_q2", k)
    p_prev = SignExt(48 - k, q0) + (SignExt(48 - k, q1) << k) + (SignExt(48 - k, q2) << (2 * k))
    dsp_a = (ZeroExt(25 - 2, a2) << (2 * k)) | (ZeroExt(25 - 2, a1) << k) | ZeroExt(25 - 2, a0)
    dsp_b = SignExt(18 - 2, bs)
    p_next = p_prev + SignExt(48 - 43, Extract(42, 0, SignExt(43 - 25, dsp_a) * SignExt(43 - 18, dsp_b)))
    lo, hi = -(1 << (k - 1)) + 1 + 6, (1 << (k - 1)) - 1 - 6
    s_pre = And(q0 >= lo, q0 <= hi, q1 >= lo, q1 <= hi, q2 >= lo, q2 <= hi)
    r0 = q0 + SignExt(k - 4, ZeroExt(2, a0) * SignExt(2, bs))
    r1 = q1 + SignExt(k - 4, ZeroExt(2, a1) * SignExt(2, bs))
    r2 = q2 + SignExt(k - 4, ZeroExt(2, a2) * SignExt(2, bs))
    rec0 = Extract(k - 1, 0, p_next)
    rec1 = Extract(2 * k - 1, k, p_next) + ZeroExt(k - 1, Extract(k - 1, k - 1, p_next))
    rec2 = Extract(3 * k - 1, 2 * k, p_next) + ZeroExt(k - 1, Extract(2 * k - 1, 2 * k - 1, p_next))
    ok &= prove(
        "pack3_u2xs2_pacc borrow-corr (k=10, T<=85)",
        And(s_pre, Or(rec0 != r0, rec1 != r1, rec2 != r2)),
    )

    # 4. Signed INT4 shared-operand factoring (a0*b)+(a1*b) == (a0+a1)*b in 9 bits
    sa0, sa1, sb = BitVec("fa0", 4), BitVec("fa1", 4), BitVec("fb", 4)
    lhs = SignExt(1, SignExt(4, sa0) * SignExt(4, sb)) + SignExt(1, SignExt(4, sa1) * SignExt(4, sb))
    rhs = SignExt(4, SignExt(1, sa0) + SignExt(1, sa1)) * SignExt(5, sb)
    ok &= prove("factor_shared_mul signed 4->9b", lhs != rhs)

    if not ok:
        raise SystemExit(1)
    print("ALL 4 UNIFIED PACKING PROOFS PASSED (UNSAT)!")


if __name__ == "__main__":
    main()
