#!/usr/bin/env python3
"""
Z3 bit-vector SMT proof for offset-binary activation-broadcast DSP48E1 packing:
  Given shared unsigned activation x in [0, 3] (UINT2) and 3 signed weights
  w0, w1, w2 in [-2, 1] (INT2):
    u_i = {~w_i[1], w_i[0]}  ==  w_i + 2  (in [0, 3])
    DSP48E1 runs strictly unsigned P <= P + A * B (k=10, T<=113):
      A[29:0] = {8'd0, u2, 8'd0, u1, 8'd0, u0}  (A[24] == 0!)
      B[17:0] = {16'd0, x}
    Shared across ALL neurons in the layer: sum_x <= sum_x + x
    Exact signed recovery: acc_i == P[10*i +: 10] - (sum_x << 1)
"""
import time
from z3 import BitVec, Concat, Extract, Not, SignExt, ZeroExt, Solver, Or, And, ULE, unsat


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
    print("=== Offset-Binary Activation-Broadcast Z3 Proofs ===")

    # 1. Single-bit MSB flip identity: {~w[1], w[0]} == w + 2 (as 3-bit signed -> unsigned)
    w = BitVec("w", 2)
    u = Concat(~Extract(1, 1, w), Extract(0, 0, w))
    ok &= prove(
        "offset_binary_msb_flip: {~w[1], w[0]} == w + 2",
        ZeroExt(1, u) != (SignExt(1, w) + 2),
    )

    # 2. Inductive step for 3-lane DSP48E1 P<=P+M + shared sum_x recovery (k=10, T<=113)
    k, tmax = 10, 113
    x = BitVec("x_u2", 2)
    w0, w1, w2 = [BitVec(n, 2) for n in ("w0", "w1", "w2")]
    u0 = Concat(~Extract(1, 1, w0), Extract(0, 0, w0))
    u1 = Concat(~Extract(1, 1, w1), Extract(0, 0, w1))
    u2 = Concat(~Extract(1, 1, w2), Extract(0, 0, w2))

    # Previous valid packed unsigned lane accumulators (<= 112*9 = 1008) and sum_x (<= 112*3 = 336)
    p0, p1, p2 = [BitVec(n, k) for n in ("p0", "p1", "p2")]
    sx = BitVec("sum_x", k)
    pre = And(ULE(p0, (tmax - 1) * 9), ULE(p1, (tmax - 1) * 9), ULE(p2, (tmax - 1) * 9), ULE(sx, (tmax - 1) * 3))

    p_prev = (ZeroExt(48 - k, p2) << (2 * k)) | (ZeroExt(48 - k, p1) << k) | ZeroExt(48 - k, p0)
    dsp_a = (ZeroExt(25 - 2, u2) << (2 * k)) | (ZeroExt(25 - 2, u1) << k) | ZeroExt(25 - 2, u0)
    dsp_b = ZeroExt(18 - 2, x)
    p_next = p_prev + SignExt(48 - 43, Extract(42, 0, SignExt(43 - 25, dsp_a) * SignExt(43 - 18, dsp_b)))
    sx_next = sx + ZeroExt(k - 2, x)

    # Exact signed accumulators recovered before & after step
    acc0_prev = p0 - (sx << 1)
    acc1_prev = p1 - (sx << 1)
    acc2_prev = p2 - (sx << 1)

    acc0_exp = acc0_prev + SignExt(k - 4, ZeroExt(2, x) * SignExt(2, w0))
    acc1_exp = acc1_prev + SignExt(k - 4, ZeroExt(2, x) * SignExt(2, w1))
    acc2_exp = acc2_prev + SignExt(k - 4, ZeroExt(2, x) * SignExt(2, w2))

    acc0_got = Extract(k - 1, 0, p_next) - (sx_next << 1)
    acc1_got = Extract(2 * k - 1, k, p_next) - (sx_next << 1)
    acc2_got = Extract(3 * k - 1, 2 * k, p_next) - (sx_next << 1)

    ok &= prove(
        "pack3_offset_u2_bcast inductive step (k=10, T<=113)",
        And(pre, Or(acc0_got != acc0_exp, acc1_got != acc1_exp, acc2_got != acc2_exp)),
    )

    if not ok:
        raise SystemExit(1)
    print("ALL OFFSET-BINARY PROOFS PASSED (UNSAT)!")


if __name__ == "__main__":
    main()
