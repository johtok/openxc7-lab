#!/usr/bin/env python3
"""
egglog v4: Expanded Reactant/XLA/MLIR-Style Algebraic + Xilinx 7-Series HW E-Graph.

Adds 20+ new Reactant-inspired rewrite rules on top of v3 while keeping ALL
contract-guarded Xilinx 7-series slice/macro lowerings in the same e-graph:
  - Constant folding:        add/sub/mul of constants, relu(const)
  - Identity / cancel:       neg(neg(x))->x, x-x->0, x+neg(y)->x-y, x*1->x, x*0->0, x<<0->x
  - Affine / FMA fusion:     add(mul(a,b), c) -> fma(a,b,c)  (DSP48E1 A*B+C!)
  - Scale / shift reassoc:   (x*c1)*c2 -> x*(c1*c2), (x<<k1)<<k2 -> x<<(k1+k2), (x*c)<<k -> x*(c<<k)
  - Symmetric FIR factoring: a*w - b*w -> (a-b)*w  (DSP48E1 AD pre-adder!)
  - Extended CSD (0 DSPs):   x*{2,3,4,5,6,7,8,9,10,12,15,16} -> pure shift/add/sub
  - Activation / QNN:        relu(relu(x))->relu(x), relu(x<<k)->relu(x)<<k, max(x,x)->x, min(x,x)->x
  - BNN / Boolean:           xor(x,x)->0, xor(x,0)->x, xnor(x,x)->1, not(not(x))->x
  - Xilinx 7-series HW:      u1_5lane, u2_u2, u2_s2_bcast, u4_tern (T<=34), pop4/5/6,
                             3:2 CSA LUT6_2, cmp6 LUT6, SRL16E/SRL32E

Run:
  uv run --no-project --with egglog python3 egglog_pass/rtlil_egglog_v4.py
"""
from __future__ import annotations
from egglog import EGraph, Expr, String, StringLike, eq, function, i64, method, rule, set_, union, var


class Rtl(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Rtl: ...

    @method(cost=0)
    @classmethod
    def const(cls, v: i64) -> Rtl: ...

    @method(cost=10)
    @classmethod
    def add(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=10)
    @classmethod
    def sub(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def neg(cls, a: Rtl) -> Rtl: ...

    @method(cost=100)
    @classmethod
    def mul(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=95)
    @classmethod
    def fma(cls, a: Rtl, b: Rtl, c: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def shl(cls, a: Rtl, k: i64) -> Rtl: ...

    @method(cost=4)
    @classmethod
    def relu(cls, a: Rtl) -> Rtl: ...

    @method(cost=8)
    @classmethod
    def max2(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=8)
    @classmethod
    def min2(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def bxor(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def bxnor(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def bnot(cls, a: Rtl) -> Rtl: ...

    # Unoptimized hardware candidates
    @method(cost=300)
    @classmethod
    def mac3_raw(cls, a0: Rtl, a1: Rtl, a2: Rtl, s: Rtl) -> Rtl: ...

    @method(cost=500)
    @classmethod
    def mac5_raw(cls, a0: Rtl, a1: Rtl, a2: Rtl, a3: Rtl, a4: Rtl, s: Rtl) -> Rtl: ...

    @method(cost=12)
    @classmethod
    def pop_raw(cls, x: Rtl, n: i64) -> Rtl: ...

    @method(cost=18)
    @classmethod
    def cmp_raw(cls, a: Rtl, b: Rtl, bits: i64) -> Rtl: ...

    @method(cost=32)
    @classmethod
    def dff_chain(cls, x: Rtl, depth: i64) -> Rtl: ...

    # Verified OpenXC7 Xilinx 7-series lowerings
    @method(cost=100)
    @classmethod
    def dsp_pack5_u1(cls, a0: Rtl, a1: Rtl, a2: Rtl, a3: Rtl, a4: Rtl, s: Rtl) -> Rtl: ...

    @method(cost=105)
    @classmethod
    def dsp_pack3_offset_bcast(cls, w0: Rtl, w1: Rtl, w2: Rtl, x: Rtl, sx: Rtl) -> Rtl: ...

    @method(cost=120)
    @classmethod
    def dsp_pack3_u4tern(cls, a0: Rtl, a1: Rtl, a2: Rtl, s: Rtl) -> Rtl: ...

    @method(cost=0)
    @classmethod
    def shared_sum_x(cls, x: Rtl) -> Rtl: ...

    @method(cost=3)
    @classmethod
    def pop_lut(cls, x: Rtl, n: i64) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def csa_lut6_2(cls, a: Rtl, b: Rtl, c: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def cmp_lut6(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def srl16e(cls, x: Rtl, depth: i64) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def srl32e(cls, x: Rtl, depth: i64) -> Rtl: ...


@function
def contract(s: Rtl) -> String: ...


@function
def max_t(s: Rtl) -> i64: ...


def build_egraph() -> EGraph:
    eg = EGraph()
    a, b, c, w, x, y, s = (var(nm, Rtl) for nm in ("a", "b", "c", "w", "x", "y", "s"))
    a0, a1, a2, a3, a4 = (var(f"a{i}", Rtl) for i in range(5))
    ca, cb, k, k1, k2, t, n, bits, depth = (
        var(nm, i64) for nm in ("ca", "cb", "k", "k1", "k2", "t", "n", "bits", "depth")
    )

    # 1. Constant folding & identities
    eg.register(
        rule(eq(e := Rtl.add(Rtl.const(ca), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.const(ca + cb))),
        rule(eq(e := Rtl.sub(Rtl.const(ca), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.const(ca - cb))),
        rule(eq(e := Rtl.mul(Rtl.const(ca), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.const(ca * cb))),
        rule(eq(e := Rtl.relu(Rtl.const(ca))).to(e), ca <= i64(0)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.relu(Rtl.const(ca))).to(e), ca > i64(0)).then(union(e).with_(Rtl.const(ca))),
        rule(eq(e := Rtl.mul(x, Rtl.const(0))).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.mul(Rtl.const(0), x)).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.mul(x, Rtl.const(1))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.mul(Rtl.const(1), x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.mul(x, Rtl.const(-1))).to(e)).then(union(e).with_(Rtl.neg(x))),
        rule(eq(e := Rtl.add(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.add(Rtl.const(0), x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.sub(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.sub(x, x)).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.neg(Rtl.neg(x))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.add(x, Rtl.neg(y))).to(e)).then(union(e).with_(Rtl.sub(x, y))),
        rule(eq(e := Rtl.shl(x, 0)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.shl(Rtl.const(0), k)).to(e)).then(union(e).with_(Rtl.const(0))),
    )

    # 2. Affine / FMA / FIR factoring / shift-scale reassociation
    eg.register(
        rule(eq(e := Rtl.add(Rtl.mul(a, b), c)).to(e)).then(union(e).with_(Rtl.fma(a, b, c))),
        rule(eq(e := Rtl.add(Rtl.mul(a, w), Rtl.mul(b, w))).to(e)).then(union(e).with_(Rtl.mul(Rtl.add(a, b), w))),
        rule(eq(e := Rtl.add(Rtl.mul(w, a), Rtl.mul(w, b))).to(e)).then(union(e).with_(Rtl.mul(w, Rtl.add(a, b)))),
        rule(eq(e := Rtl.sub(Rtl.mul(a, w), Rtl.mul(b, w))).to(e)).then(union(e).with_(Rtl.mul(Rtl.sub(a, b), w))),
        rule(eq(e := Rtl.mul(Rtl.mul(x, Rtl.const(ca)), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.mul(x, Rtl.const(ca * cb)))),
        rule(eq(e := Rtl.shl(Rtl.shl(x, k1), k2)).to(e)).then(union(e).with_(Rtl.shl(x, k1 + k2))),
        rule(eq(e := Rtl.shl(Rtl.mul(x, Rtl.const(ca)), k)).to(e)).then(union(e).with_(Rtl.mul(x, Rtl.const(ca << k)))),
    )

    # 3. Extended CSD strength reduction (0 DSP48E1!)
    eg.register(
        rule(eq(e := Rtl.mul(x, Rtl.const(2))).to(e)).then(union(e).with_(Rtl.shl(x, 1))),
        rule(eq(e := Rtl.mul(x, Rtl.const(3))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 1), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(4))).to(e)).then(union(e).with_(Rtl.shl(x, 2))),
        rule(eq(e := Rtl.mul(x, Rtl.const(5))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 2), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(6))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 2), Rtl.shl(x, 1)))),
        rule(eq(e := Rtl.mul(x, Rtl.const(7))).to(e)).then(union(e).with_(Rtl.sub(Rtl.shl(x, 3), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(8))).to(e)).then(union(e).with_(Rtl.shl(x, 3))),
        rule(eq(e := Rtl.mul(x, Rtl.const(9))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 3), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(10))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 3), Rtl.shl(x, 1)))),
        rule(eq(e := Rtl.mul(x, Rtl.const(12))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 3), Rtl.shl(x, 2)))),
        rule(eq(e := Rtl.mul(x, Rtl.const(15))).to(e)).then(union(e).with_(Rtl.sub(Rtl.shl(x, 4), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(16))).to(e)).then(union(e).with_(Rtl.shl(x, 4))),
    )

    # 4. QNN activation / max-min / BNN Boolean rules
    eg.register(
        rule(eq(e := Rtl.relu(Rtl.relu(x))).to(e)).then(union(e).with_(Rtl.relu(x))),
        rule(eq(e := Rtl.relu(Rtl.shl(x, k))).to(e), k >= i64(0)).then(union(e).with_(Rtl.shl(Rtl.relu(x), k))),
        rule(eq(e := Rtl.max2(x, x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.min2(x, x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.max2(x, Rtl.min2(x, y))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.bxor(x, x)).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.bxor(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.bxnor(x, x)).to(e)).then(union(e).with_(Rtl.const(1))),
        rule(eq(e := Rtl.bnot(Rtl.bnot(x))).to(e)).then(union(e).with_(x)),
    )

    # 5. Verified Xilinx 7-Series slice/macro rules (contract-guarded)
    eg.register(
        rule(eq(e := Rtl.mac5_raw(a0, a1, a2, a3, a4, s)).to(e), eq(contract(s)).to(String("u1_u1")), eq(max_t(s)).to(t), t <= i64(31))
            .then(union(e).with_(Rtl.dsp_pack5_u1(a0, a1, a2, a3, a4, s))),
        rule(eq(e := Rtl.mac3_raw(a0, a1, a2, s)).to(e), eq(contract(s)).to(String("u2_s2_bcast")), eq(max_t(s)).to(t), t <= i64(113))
            .then(union(e).with_(Rtl.dsp_pack3_offset_bcast(a0, a1, a2, s, Rtl.shared_sum_x(s)))),
        rule(eq(e := Rtl.mac3_raw(a0, a1, a2, s)).to(e), eq(contract(s)).to(String("u4_tern")), eq(max_t(s)).to(t), t <= i64(34))
            .then(union(e).with_(Rtl.dsp_pack3_u4tern(a0, a1, a2, s))),
        rule(eq(e := Rtl.pop_raw(x, n)).to(e), n >= i64(4), n <= i64(6)).then(union(e).with_(Rtl.pop_lut(x, n))),
        rule(eq(e := Rtl.add(Rtl.add(a, b), c)).to(e)).then(union(e).with_(Rtl.csa_lut6_2(a, b, c))),
        rule(eq(e := Rtl.cmp_raw(a, b, bits)).to(e), bits <= i64(6)).then(union(e).with_(Rtl.cmp_lut6(a, b))),
        rule(eq(e := Rtl.dff_chain(x, depth)).to(e), depth >= i64(2), depth <= i64(16)).then(union(e).with_(Rtl.srl16e(x, depth))),
        rule(eq(e := Rtl.dff_chain(x, depth)).to(e), depth >= i64(17), depth <= i64(32)).then(union(e).with_(Rtl.srl32e(x, depth))),
    )
    return eg


def main():
    print("=== egglog v4: Expanded Reactant/XLA-Style + Xilinx 7-Series HW E-Graph ===")
    eg = build_egraph()
    s_ob = eg.let("s_ob", Rtl.var("x_pix"))
    s_bad = eg.let("s_bad", Rtl.var("bt_overflow"))
    eg.register(
        set_(contract(s_ob)).to(String("u2_s2_bcast")), set_(max_t(s_ob)).to(i64(64)),
        set_(contract(s_bad)).to(String("u4_tern")), set_(max_t(s_bad)).to(i64(64)),
    )

    tests = [
        ("Scale reassoc + CSD x12",
         eg.let("t1", Rtl.shl(Rtl.mul(Rtl.mul(Rtl.var("x"), Rtl.const(2)), Rtl.const(3)), 1)),
         'add(Rtl.shl(Rtl.var("x"), 3), Rtl.shl(Rtl.var("x"), 2))'),
        ("Symmetric FIR sub factoring",
         eg.let("t2", Rtl.sub(Rtl.mul(Rtl.var("a"), Rtl.var("w")), Rtl.mul(Rtl.var("b"), Rtl.var("w")))),
         'mul(Rtl.sub(Rtl.var("a"), Rtl.var("b")), Rtl.var("w"))'),
        ("Affine MAC -> FMA (DSP48E1)",
         eg.let("t3", Rtl.add(Rtl.mul(Rtl.var("a"), Rtl.var("b")), Rtl.var("c"))),
         "fma("),
        ("Cancel neg(neg(x)) + x-x",
         eg.let("t4", Rtl.add(Rtl.neg(Rtl.neg(Rtl.var("x"))), Rtl.sub(Rtl.var("y"), Rtl.var("y")))),
         'Rtl.var("x")'),
        ("QNN relu(relu(x<<2)) hoist",
         eg.let("t5", Rtl.relu(Rtl.relu(Rtl.shl(Rtl.var("a"), 2)))),
         "Rtl.relu(Rtl.shl("),
        ("QNN max(x, min(x,y)) absorb",
         eg.let("t6", Rtl.max2(Rtl.var("x"), Rtl.min2(Rtl.var("x"), Rtl.var("y")))),
         'Rtl.var("x")'),
        ("BNN xnor(x,x) + not(not(y))",
         eg.let("t7", Rtl.add(Rtl.bxnor(Rtl.var("x"), Rtl.var("x")), Rtl.bnot(Rtl.bnot(Rtl.var("y"))))),
         'add(Rtl.const(1), Rtl.var("y"))'),
        ("HW u2_s2_bcast (T=64 <= 113)",
         eg.let("t8", Rtl.mac3_raw(Rtl.var("w0"), Rtl.var("w1"), Rtl.var("w2"), s_ob)),
         "dsp_pack3_offset_bcast"),
        ("HW u4_tern GUARD (T=64 > 34)",
         eg.let("t9", Rtl.mac3_raw(Rtl.var("q0"), Rtl.var("q1"), Rtl.var("q2"), s_bad)),
         "mac3_raw"),
        ("HW pop4 -> LUT4",
         eg.let("t10", Rtl.pop_raw(Rtl.var("xn"), 4)),
         "pop_lut"),
        ("HW dff_chain(16) -> SRL16E",
         eg.let("t11", Rtl.dff_chain(Rtl.var("tap"), 16)),
         "srl16e"),
    ]

    eg.run(10)
    for label, expr, expected in tests:
        out = str(eg.extract(expr))
        print(f"  [{label:30s}] -> {out}")
        assert expected in out, f"FAIL {label}: expected {expected!r} in {out!r}"

    print(f"\nPASS: ALL {len(tests)}/{len(tests)} EGGLOG v4 EXTRACTIONS VERIFIED!")


if __name__ == "__main__":
    main()
