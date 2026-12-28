#!/usr/bin/env python3
"""
Bitwuzla QF_BV Formal Proofs for Majority-Inverter Graph (MIG) Rewrite Axioms.
Native 3-input majority matches Xilinx CARRY4 and LUT6_2 3:2 CSA directly!
Proves all 4 canonical MIG axioms UNSAT in milliseconds.
"""
from __future__ import annotations
import time
import bitwuzla as bz


def main() -> None:
    print("=== Bitwuzla QF_BV Formal Proofs: MIG (Majority-Inverter Graph) Axioms ===")
    tm = bz.TermManager()
    bv1 = tm.mk_bv_sort(1)
    z0, z1 = tm.mk_bv_value(bv1, 0), tm.mk_bv_value(bv1, 1)
    a, b, c, d, e = (tm.mk_const(bv1, nm) for nm in ("a", "b", "c", "d", "e"))
    b_and = lambda x, y: tm.mk_term(bz.Kind.BV_AND, [x, y])
    b_or = lambda x, y: tm.mk_term(bz.Kind.BV_OR, [x, y])
    b_not = lambda x: tm.mk_term(bz.Kind.BV_NOT, [x])
    maj = lambda x, y, z: b_or(b_and(x, y), b_or(b_and(x, z), b_and(y, z)))
    ne = lambda x, y: tm.mk_term(bz.Kind.DISTINCT, [x, y])

    axioms = [
        ("mig_maj_zero  (M(a,b,0) == a&b)", maj(a, b, z0), b_and(a, b)),
        ("mig_maj_one   (M(a,b,1) == a|b)", maj(a, b, z1), b_or(a, b)),
        ("mig_invert    (M(!a,!b,!c) == !M(a,b,c))", maj(b_not(a), b_not(b), b_not(c)), b_not(maj(a, b, c))),
        ("mig_majority  (M(a,a,b) == a)", maj(a, a, b), a),
        ("mig_distrib   (M(a,b,M(c,d,e)) == M(M(a,b,c),M(a,b,d),e))",
         maj(a, b, maj(c, d, e)), maj(maj(a, b, c), maj(a, b, d), e)),
    ]
    tot = 0.0
    for name, lhs, rhs in axioms:
        t0 = time.perf_counter()
        s = bz.Bitwuzla(tm, bz.Options())
        s.assert_formula(ne(lhs, rhs))
        res = s.check_sat()
        dt = (time.perf_counter() - t0) * 1000.0
        tot += dt
        assert res == bz.Result.UNSAT, f"FAIL {name}: {res}"
        print(f"  [UNSAT] {name:56s} ({dt:.2f} ms)")
    print(f"\nALL 5/5 MIG AXIOMS PROVEN UNSAT in {tot:.2f} ms!")


if __name__ == "__main__":
    main()
