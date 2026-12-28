#!/usr/bin/env python3
"""
Upgraded egglog v2 Equality-Saturation Rewriter for FPGA DSP48E1 Synthesis.
Incorporates the exact two improvements identified from SkyEgg (arXiv:2511.15323)
and Churchroad (arXiv:2411.11036):
  1. Functional/relational contract guards directly inside egglog (`contract(s)`,
     `max_t(s)`) so packing rewrites fire ONLY when mathematically legal!
     (Demonstrated live: illegal ternary T=64 > 34 stays unpacked `mac3_raw`!)
  2. DAG-aware shared subexpression node (`shared_sum_x(s)`) modeling the single
     shared `sum_x` accumulator across all packed DSP48E1 groups in `-offset-bcast`.
"""
from __future__ import annotations
from egglog import EGraph, Expr, String, StringLike, eq, function, i64, method, rule, set_, union, var


class Mac(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Mac: ...

    @method(cost=300)
    @classmethod
    def mac3_raw(cls, a0: Mac, a1: Mac, a2: Mac, shared: Mac) -> Mac: ...

    @method(cost=100)
    @classmethod
    def pack3_u2_zero_corr(cls, a0: Mac, a1: Mac, a2: Mac, b_u2: Mac) -> Mac: ...

    @method(cost=105)
    @classmethod
    def pack3_offset_u2_bcast(cls, w0: Mac, w1: Mac, w2: Mac, x_u2: Mac, sx: Mac) -> Mac: ...

    @method(cost=120)
    @classmethod
    def pack3_u4xtern_borrow(cls, a0: Mac, a1: Mac, a2: Mac, bt: Mac) -> Mac: ...

    @method(cost=0)
    @classmethod
    def shared_sum_x(cls, x: Mac) -> Mac: ...


@function
def contract(s: Mac) -> String: ...


@function
def max_t(s: Mac) -> i64: ...


def main():
    print("=== egglog v2: Contract-Guarded + DAG-Shared DSP48E1 Rewriter ===")
    eg = EGraph()

    a0, a1, a2, s = var("a0", Mac), var("a1", Mac), var("a2", Mac), var("s", Mac)
    t = var("t", i64)

    eg.register(
        rule(
            eq(e := Mac.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u2_u2")),
            eq(max_t(s)).to(t),
            t <= i64(113),
        ).then(union(e).with_(Mac.pack3_u2_zero_corr(a0, a1, a2, s))),
        rule(
            eq(e := Mac.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u2_s2_bcast")),
            eq(max_t(s)).to(t),
            t <= i64(113),
        ).then(union(e).with_(Mac.pack3_offset_u2_bcast(a0, a1, a2, s, Mac.shared_sum_x(s)))),
        rule(
            eq(e := Mac.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u4_tern")),
            eq(max_t(s)).to(t),
            t <= i64(34),
        ).then(union(e).with_(Mac.pack3_u4xtern_borrow(a0, a1, a2, s))),
    )

    s_u2 = eg.let("s_u2", Mac.var("b_u2"))
    s_ob = eg.let("s_ob", Mac.var("cur_pix"))
    s_tn = eg.let("s_tn", Mac.var("bt"))
    s_bad = eg.let("s_bad", Mac.var("bt_overflow"))

    e_u2 = eg.let("e_u2", Mac.mac3_raw(Mac.var("a0"), Mac.var("a1"), Mac.var("a2"), s_u2))
    e_ob = eg.let("e_ob", Mac.mac3_raw(Mac.var("w0"), Mac.var("w1"), Mac.var("w2"), s_ob))
    e_tn = eg.let("e_tn", Mac.mac3_raw(Mac.var("p0"), Mac.var("p1"), Mac.var("p2"), s_tn))
    e_bad = eg.let("e_bad", Mac.mac3_raw(Mac.var("q0"), Mac.var("q1"), Mac.var("q2"), s_bad))

    eg.register(
        set_(contract(s_u2)).to(String("u2_u2")), set_(max_t(s_u2)).to(i64(64)),
        set_(contract(s_ob)).to(String("u2_s2_bcast")), set_(max_t(s_ob)).to(i64(64)),
        set_(contract(s_tn)).to(String("u4_tern")), set_(max_t(s_tn)).to(i64(32)),
        set_(contract(s_bad)).to(String("u4_tern")), set_(max_t(s_bad)).to(i64(64)),
    )
    eg.run(4)

    for label, e, expected in [
        ("u2_u2 (T=64 <= 113)",        e_u2,  "pack3_u2_zero_corr"),
        ("u2_s2_bcast (T=64 <= 113)",  e_ob,  "pack3_offset_u2_bcast"),
        ("u4_tern (T=32 <= 34)",       e_tn,  "pack3_u4xtern_borrow"),
        ("u4_tern_OVERFLOW (T=64>34)", e_bad, "mac3_raw"),
    ]:
        out = str(eg.extract(e))
        print(f"  [{label:28s}] -> {out}")
        assert expected in out, f"Expected {expected}, got {out}"

    print("\nALL 4 CONTRACT-GUARDED EGGLOG v2 EXTRACTIONS VERIFIED!")


if __name__ == "__main__":
    main()
