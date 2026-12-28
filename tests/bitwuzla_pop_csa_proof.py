#!/usr/bin/env python3
"""
Bitwuzla QF_BV Formal Equivalence Proofs for:
  1. pack_popcount_lut6.cc INIT constants (pop4, pop5, pop6 — all 3 output bits!)
  2. pack_csa_lut6.cc LUT6_2 3:2 CSA INIT constant (0x96969696_E8E8E8E8)

Proves symbolically over ALL input combinations that each Xilinx LUT INIT mask
matches exact integer arithmetic popcount / full-adder semantics.

Run:
  uv run --no-project --with bitwuzla python3 tests/bitwuzla_pop_csa_proof.py
"""
from __future__ import annotations
import time
import bitwuzla as bz


def eval_lut(tm: bz.TermManager, init_val: int, width: int, idx_bv):
    res = tm.mk_bv_value(tm.mk_bv_sort(1), 0)
    bv_idx_sort = idx_bv.sort()
    for a in range(1 << width):
        if (init_val >> a) & 1:
            cond = tm.mk_term(bz.Kind.EQUAL, [idx_bv, tm.mk_bv_value(bv_idx_sort, a)])
            res = tm.mk_term(bz.Kind.ITE, [cond, tm.mk_bv_value(tm.mk_bv_sort(1), 1), res])
    return res


def main() -> None:
    print("=== Bitwuzla QF_BV Formal Proofs: pop4/pop5/pop6 + LUT6_2 3:2 CSA ===")
    tm = bz.TermManager()
    bv1 = tm.mk_bv_sort(1)
    bv3 = tm.mk_bv_sort(3)
    tot_ms = 0.0

    # 1. pop4 / pop5 / pop6 exact INIT verification
    tables = [
        ("pop4_lut4", 4, [0x6996, 0x7EE8, 0x8000]),
        ("pop5_lut5", 5, [0x96696996, 0x177E7EE8, 0xE8808000]),
        ("pop6_lut6", 6, [0x6996966996696996, 0x8117177E177E7EE8, 0xFEE8E880E8808000]),
    ]
    for name, n, inits in tables:
        t0 = time.perf_counter()
        x = tm.mk_const(tm.mk_bv_sort(n), f"x_{n}")
        # Sum of n 1-bit slices in 3-bit BV
        acc = tm.mk_bv_value(bv3, 0)
        for i in range(n):
            b = tm.mk_term(bz.Kind.BV_EXTRACT, [x], [i, i])
            ext = tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [b], [2])
            acc = tm.mk_term(bz.Kind.BV_ADD, [acc, ext])
        lut_out = tm.mk_term(
            bz.Kind.BV_CONCAT,
            [eval_lut(tm, inits[2], n, x),
             tm.mk_term(bz.Kind.BV_CONCAT, [eval_lut(tm, inits[1], n, x), eval_lut(tm, inits[0], n, x)])],
        )
        s = bz.Bitwuzla(tm, bz.Options())
        s.assert_formula(tm.mk_term(bz.Kind.DISTINCT, [acc, lut_out]))
        res = s.check_sat()
        dt = (time.perf_counter() - t0) * 1000.0
        tot_ms += dt
        assert res == bz.Result.UNSAT, f"FAIL {name}: {res}"
        print(f"  [UNSAT] {name:24s} ({dt:5.2f} ms)")

    # 2. LUT6_2 3:2 CSA (INIT = 0x96969696_E8E8E8E8, I0=a,I1=b,I2=c,I3=0,I4=0,I5=1)
    t0 = time.perf_counter()
    abc = tm.mk_const(tm.mk_bv_sort(3), "abc")
    z2 = tm.mk_bv_value(tm.mk_bv_sort(2), 0)
    o5_idx = tm.mk_term(bz.Kind.BV_CONCAT, [z2, abc])  # {0,0,c,b,a}
    init_o5 = 0xE8E8E8E8
    init_o6 = 0x96969696
    o5 = eval_lut(tm, init_o5, 5, o5_idx)
    o6 = eval_lut(tm, init_o6, 5, o5_idx)
    csa_sum = tm.mk_term(bz.Kind.BV_ADD, [
        tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [o6], [1]),
        tm.mk_term(bz.Kind.BV_CONCAT, [o5, tm.mk_bv_value(bv1, 0)]),
    ])
    ref = tm.mk_bv_value(tm.mk_bv_sort(2), 0)
    for i in range(3):
        bi = tm.mk_term(bz.Kind.BV_EXTRACT, [abc], [i, i])
        ref = tm.mk_term(bz.Kind.BV_ADD, [ref, tm.mk_term(bz.Kind.BV_ZERO_EXTEND, [bi], [1])])
    s = bz.Bitwuzla(tm, bz.Options())
    s.assert_formula(tm.mk_term(bz.Kind.DISTINCT, [csa_sum, ref]))
    res = s.check_sat()
    dt = (time.perf_counter() - t0) * 1000.0
    tot_ms += dt
    assert res == bz.Result.UNSAT, f"FAIL csa_lut6_2: {res}"
    print(f"  [UNSAT] {'csa_lut6_2_3to2':24s} ({dt:5.2f} ms)")
    print(f"\nALL 4/4 BITWUZLA PROOFS UNSAT in {tot_ms:.2f} ms total!")


if __name__ == "__main__":
    main()
