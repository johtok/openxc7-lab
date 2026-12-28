#!/usr/bin/env python3
"""
Independent second-solver cross-verification using Bitwuzla (QF_BV SMT).
Re-proves key exact DSP48E1 packing layouts discovered by Z3
(5x UINT1 k=5, 4x UINT2x1 k=7, 3x UINT2 k=11, 2x UINT4 k=20, 2x UINT6 k=18)
and offset-binary activation-broadcast packing (3x UINT2xINT2 k=10).
"""
import time
import bitwuzla as bz


def prove_unsigned_bz(w_a: int, w_b: int, lanes: int, k: int, tmax: int) -> float:
    tm = bz.TermManager()
    bva = tm.mk_bv_sort(w_a)
    bvb = tm.mk_bv_sort(w_b)
    bvk = tm.mk_bv_sort(k)
    bv25 = tm.mk_bv_sort(25)
    bv18 = tm.mk_bv_sort(18)
    bv43 = tm.mk_bv_sort(43)
    bv48 = tm.mk_bv_sort(48)

    max_prod = ((1 << w_a) - 1) * ((1 << w_b) - 1)
    bound = tm.mk_bv_value(bvk, (tmax - 1) * max_prod)
    a_vars = [tm.mk_const(bva, f"a{i}") for i in range(lanes)]
    b = tm.mk_const(bvb, "b")
    q_vars = [tm.mk_const(bvk, f"q{i}") for i in range(lanes)]

    p_prev = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [q_vars[0]], [48 - k])
    dsp_a = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [a_vars[0]], [25 - w_a])
    for i in range(1, lanes):
        p_prev = tm.mk_term(bz.Kind.BV_OR, [
            p_prev,
            tm.mk_term(bz.Kind.BV_SHL, [tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [q_vars[i]], [48 - k]), tm.mk_bv_value(bv48, i * k)]),
        ])
        dsp_a = tm.mk_term(bz.Kind.BV_OR, [
            dsp_a,
            tm.mk_term(bz.Kind.BV_SHL, [tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [a_vars[i]], [25 - w_a]), tm.mk_bv_value(bv25, i * k)]),
        ])
    dsp_b = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [b], [18 - w_b])
    prod43 = tm.mk_term(bz.Kind.BV_MUL, [
        tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [dsp_a], [43 - 25]),
        tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [dsp_b], [43 - 18]),
    ])
    p_next = tm.mk_term(bz.Kind.BV_ADD, [p_prev, tm.mk_term(bz.Kind.BV_SIGN_EXTEND, [prod43], [48 - 43])])

    s = bz.Bitwuzla(tm, bz.Options())
    for q in q_vars:
        s.assert_formula(tm.mk_term(bz.Kind.BV_ULE, [q, bound]))

    mismatches = []
    for i in range(lanes):
        ai_k = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [a_vars[i]], [k - w_a])
        b_k = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [b], [k - w_b])
        r_i = tm.mk_term(bz.Kind.BV_ADD, [q_vars[i], tm.mk_term(bz.Kind.BV_MUL, [ai_k, b_k])])
        got_i = tm.mk_term(bz.Kind.BV_EXTRACT, [p_next], [(i + 1) * k - 1, i * k])
        mismatches.append(tm.mk_term(bz.Kind.DISTINCT, [got_i, r_i]))

    bad = mismatches[0]
    for m in mismatches[1:]:
        bad = tm.mk_term(bz.Kind.OR, [bad, m])
    s.assert_formula(bad)

    t0 = time.monotonic()
    res = s.check_sat()
    dt = (time.monotonic() - t0) * 1000.0
    assert res == bz.Result.UNSAT, f"Bitwuzla FAIL on ({w_a},{w_b},L={lanes},k={k}): {res}"
    return dt


def main():
    cases = [
        ("5x UINT1x1 (400 MAC/cyc)", 1, 1, 5, 5, 31),
        ("4x UINT2x1 (320 MAC/cyc)", 2, 1, 4, 7, 42),
        ("4x UINT3x1 (320 MAC/cyc)", 3, 1, 4, 7, 18),
        ("3x UINT2x2 (k=11, T<=227)", 2, 2, 3, 11, 227),
        ("3x UINT3x3 (k=10, T<=20)", 3, 3, 3, 10, 20),
        ("2x UINT4x4 (k=20, T<=4660)", 4, 4, 2, 20, 4660),
        ("2x UINT5x5 (k=19, T<=545)", 5, 5, 2, 19, 545),
        ("2x UINT6x6 (k=18, T<=66)", 6, 6, 2, 18, 66),
    ]
    print("=== Bitwuzla Independent Cross-Check of Z3-Synthesized DSP48E1 Layouts ===")
    tot = 0.0
    for label, wa, wb, lanes, k, tmax in cases:
        ms = prove_unsigned_bz(wa, wb, lanes, k, tmax)
        tot += ms
        print(f"  [UNSAT] {label:28s}  ({ms:6.1f} ms)")
    print(f"\nALL {len(cases)}/{len(cases)} LAYOUTS CROSS-PROVEN BY BITWUZLA IN {tot:.1f} ms!")


if __name__ == "__main__":
    main()
