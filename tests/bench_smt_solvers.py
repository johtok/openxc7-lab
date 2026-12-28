#!/usr/bin/env python3
"""
Side-by-side QF_BV SMT solver benchmark: Z3 vs Bitwuzla
on our hardest exact DSP48E1 packing proof:
  pack2_8s (two signed 8-bit products packed into one DSP48E1 25x18 multiplier).
"""
import time


def bench_z3():
    from z3 import BitVec, Extract, SignExt, ZeroExt, Solver, Or, unsat
    a0, a1, b = BitVec("a0", 8), BitVec("a1", 8), BitVec("b", 8)
    dsp_a = (SignExt(17, a1) << 16) + SignExt(17, a0)
    dsp_b = SignExt(10, b)
    p = Extract(42, 0, SignExt(18, dsp_a) * SignExt(25, dsp_b))
    p0_exp = SignExt(8, a0) * SignExt(8, b)
    p1_exp = SignExt(8, a1) * SignExt(8, b)
    p0_got = Extract(15, 0, p)
    p1_got = Extract(31, 16, p) + ZeroExt(15, Extract(15, 15, p))
    s = Solver()
    s.add(Or(p0_got != p0_exp, p1_got != p1_exp))
    t0 = time.monotonic()
    res = s.check()
    dt = (time.monotonic() - t0) * 1000.0
    assert res == unsat, f"Z3 unexpected: {res}"
    return dt


def bench_bitwuzla():
    import bitwuzla as bz
    tm = bz.TermManager()
    bv8 = tm.mk_bv_sort(8)
    bv16 = tm.mk_bv_sort(16)
    bv25 = tm.mk_bv_sort(25)
    bv18 = tm.mk_bv_sort(18)
    bv43 = tm.mk_bv_sort(43)

    a0 = tm.mk_const(bv8, "a0")
    a1 = tm.mk_const(bv8, "a1")
    b = tm.mk_const(bv8, "b")

    a1_25 = tm.mk_term(bz.Kind.BV_SHL, [tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [a1], [17]), tm.mk_bv_value(bv25, 16)])
    a0_25 = tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [a0], [17])
    dsp_a = tm.mk_term(bz.Kind.BV_ADD, [a1_25, a0_25])
    dsp_b = tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [b], [10])
    p = tm.mk_term(bz.Kind.BV_MUL, [
        tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [dsp_a], [18]),
        tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [dsp_b], [25]),
    ])

    b16 = tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [b], [8])
    p0_exp = tm.mk_term(bz.Kind.BV_MUL, [tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [a0], [8]), b16])
    p1_exp = tm.mk_term(bz.Kind.BV_MUL, [tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [a1], [8]), b16])
    p0_got = tm.mk_term(bz.Kind.BV_EXTRACT, [p], [15, 0])
    p1_hi = tm.mk_term(bz.Kind.BV_EXTRACT, [p], [31, 16])
    p0_sgn = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [tm.mk_term(bz.Kind.BV_EXTRACT, [p], [15, 15])], [15])
    p1_got = tm.mk_term(bz.Kind.BV_ADD, [p1_hi, p0_sgn])

    bad = tm.mk_term(bz.Kind.OR, [
        tm.mk_term(bz.Kind.DISTINCT, [p0_got, p0_exp]),
        tm.mk_term(bz.Kind.DISTINCT, [p1_got, p1_exp]),
    ])
    opts = bz.Options()
    s = bz.Bitwuzla(tm, opts)
    s.assert_formula(bad)
    t0 = time.monotonic()
    res = s.check_sat()
    dt = (time.monotonic() - t0) * 1000.0
    assert res == bz.Result.UNSAT, f"Bitwuzla unexpected: {res}"
    return dt


def main():
    print("=== QF_BV SMT Solver Benchmark: pack2_8s DSP48E1 proof (UNSAT) ===")
    dt_bw = bench_bitwuzla()
    print(f"  Bitwuzla : {dt_bw:8.1f} ms  (UNSAT)")
    dt_z3 = bench_z3()
    print(f"  Z3       : {dt_z3:8.1f} ms  (UNSAT)")
    print(f"  Speedup  : Bitwuzla is {dt_z3 / max(dt_bw, 0.1):.2f}x faster than Z3!")


if __name__ == "__main__":
    main()
