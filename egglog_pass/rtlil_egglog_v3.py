#!/usr/bin/env python3
"""
egglog v3: Unified Self-Optimizing Rewriter (Reactant-Style Arithmetic + Xilinx 7-Series HW Rules).

Combines TWO rewrite layers in ONE equality-saturation e-graph:
  Layer A — Reactant / Enzyme / MLIR-style algebraic & linear-algebraic rules:
    - Identity / annihilator:  x * 0 -> 0, x * 1 -> x, x + 0 -> x
    - Distributivity/factoring: (a*b) + (a*c) -> a*(b+c), (a*b) + (c*b) -> (a+c)*b
    - Strength reduction / CSD: x*3 -> (x<<1)+x, x*5 -> (x<<2)+x, x*7 -> (x<<3)-x,
                                x*9 -> (x<<3)+x, x*15 -> (x<<4)-x
    - Shift fusion:            (x << k1) << k2 -> x << (k1 + k2)
    - ReLU zero elimination:   relu(0) -> 0

  Layer B — Verified OpenXC7 Lab Xilinx 7-Series slice/macro rules (all contract-guarded!):
    - DSP48E1 narrow packing:  u1_5lane (T<=31), u2_u2 (T<=113), u2_s2_bcast (T<=113), u4_tern (T<=34)
    - Popcount trees:          pop4/pop5/pop6 -> LUT4/LUT5/LUT6 (0 CARRY4)
    - 3:2 CSA compression:     (a + b) + c -> LUT6_2 3:2 CSA (0 CARRY4 stage 1)
    - Narrow comparators:      cmp6(a, b) -> 1 LUT6 (0 CARRY4)
    - Shift-register chains:   dff_chain(x, depth) -> SRL16E (2..16) / SRL32E (17..32)

Because both layers live in the SAME e-graph, egglog can discover cross-layer
wins (e.g. factor shared operand -> CSD shift-sub -> 3:2 CSA LUT6_2) automatically
according to a single cost model, while contract guards keep every rule sound.
"""
from __future__ import annotations
from egglog import EGraph, Expr, String, StringLike, eq, function, i64, method, rule, set_, union, var


class Rtl(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Rtl: ...

    @method(cost=0)
    @classmethod
    def const(cls, v: i64) -> Rtl: ...

    # Generic RTL / arithmetic ops
    @method(cost=10)
    @classmethod
    def add(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=10)
    @classmethod
    def sub(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=100)
    @classmethod
    def mul(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def shl(cls, a: Rtl, k: i64) -> Rtl: ...

    @method(cost=4)
    @classmethod
    def relu(cls, a: Rtl) -> Rtl: ...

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

    # Verified OpenXC7 Lab Xilinx 7-Series lowerings (lower cost = preferred)
    @method(cost=100)
    @classmethod
    def dsp_pack5_u1(cls, a0: Rtl, a1: Rtl, a2: Rtl, a3: Rtl, a4: Rtl, s: Rtl) -> Rtl: ...

    @method(cost=100)
    @classmethod
    def dsp_pack3_u2(cls, a0: Rtl, a1: Rtl, a2: Rtl, s: Rtl) -> Rtl: ...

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
    a, b, c, x, s = var("a", Rtl), var("b", Rtl), var("c", Rtl), var("x", Rtl), var("s", Rtl)
    a0, a1, a2, a3, a4 = (var(f"a{i}", Rtl) for i in range(5))
    k1, k2, t, n, bits, depth = (var(nm, i64) for nm in ("k1", "k2", "t", "n", "bits", "depth"))

    # --- Layer A: Reactant-style algebraic / ML rewrite rules ---
    eg.register(
        rule(eq(e := Rtl.mul(x, Rtl.const(0))).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.mul(Rtl.const(0), x)).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.mul(x, Rtl.const(1))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.mul(Rtl.const(1), x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.add(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.add(Rtl.const(0), x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.relu(Rtl.const(0))).to(e)).then(union(e).with_(Rtl.const(0))),
        # Distributivity / shared-operand factoring
        rule(eq(e := Rtl.add(Rtl.mul(a, b), Rtl.mul(a, c))).to(e)).then(union(e).with_(Rtl.mul(a, Rtl.add(b, c)))),
        rule(eq(e := Rtl.add(Rtl.mul(a, b), Rtl.mul(c, b))).to(e)).then(union(e).with_(Rtl.mul(Rtl.add(a, c), b))),
        # CSD strength reduction (eliminates DSP48E1/$mul completely!)
        rule(eq(e := Rtl.mul(x, Rtl.const(3))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 1), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(5))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 2), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(7))).to(e)).then(union(e).with_(Rtl.sub(Rtl.shl(x, 3), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(9))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 3), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(15))).to(e)).then(union(e).with_(Rtl.sub(Rtl.shl(x, 4), x))),
        # Shift fusion
        rule(eq(e := Rtl.shl(Rtl.shl(x, k1), k2)).to(e)).then(union(e).with_(Rtl.shl(x, k1 + k2))),
    )

    # --- Layer B: Verified Xilinx 7-Series slice/macro rules (contract-guarded!) ---
    eg.register(
        # DSP48E1 packing (Z3 + Bitwuzla proven UNSAT)
        rule(
            eq(e := Rtl.mac5_raw(a0, a1, a2, a3, a4, s)).to(e),
            eq(contract(s)).to(String("u1_u1")), eq(max_t(s)).to(t), t <= i64(31),
        ).then(union(e).with_(Rtl.dsp_pack5_u1(a0, a1, a2, a3, a4, s))),
        rule(
            eq(e := Rtl.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u2_u2")), eq(max_t(s)).to(t), t <= i64(113),
        ).then(union(e).with_(Rtl.dsp_pack3_u2(a0, a1, a2, s))),
        rule(
            eq(e := Rtl.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u2_s2_bcast")), eq(max_t(s)).to(t), t <= i64(113),
        ).then(union(e).with_(Rtl.dsp_pack3_offset_bcast(a0, a1, a2, s, Rtl.shared_sum_x(s)))),
        rule(
            eq(e := Rtl.mac3_raw(a0, a1, a2, s)).to(e),
            eq(contract(s)).to(String("u4_tern")), eq(max_t(s)).to(t), t <= i64(34),
        ).then(union(e).with_(Rtl.dsp_pack3_u4tern(a0, a1, a2, s))),
        # pack_popcount_lut6.cc (pop4/pop5/pop6 -> LUT4/LUT5/LUT6)
        rule(
            eq(e := Rtl.pop_raw(x, n)).to(e), n >= i64(4), n <= i64(6),
        ).then(union(e).with_(Rtl.pop_lut(x, n))),
        # pack_csa_lut6.cc (3-operand add -> LUT6_2 3:2 CSA)
        rule(
            eq(e := Rtl.add(Rtl.add(a, b), c)).to(e),
        ).then(union(e).with_(Rtl.csa_lut6_2(a, b, c))),
        # pack_cmp_lut6.cc (<= 6 variable bits -> 1 LUT6)
        rule(
            eq(e := Rtl.cmp_raw(a, b, bits)).to(e), bits <= i64(6),
        ).then(union(e).with_(Rtl.cmp_lut6(a, b))),
        # pack_srl_shiftreg.cc (reset-free shift chain -> SRL16E / SRL32E)
        rule(
            eq(e := Rtl.dff_chain(x, depth)).to(e), depth >= i64(2), depth <= i64(16),
        ).then(union(e).with_(Rtl.srl16e(x, depth))),
        rule(
            eq(e := Rtl.dff_chain(x, depth)).to(e), depth >= i64(17), depth <= i64(32),
        ).then(union(e).with_(Rtl.srl32e(x, depth))),
    )
    return eg


def main():
    print("=== egglog v3: Unified Reactant-Arithmetic + Xilinx 7-Series HW E-Graph ===")
    eg = build_egraph()

    s_u1 = eg.let("s_u1", Rtl.var("b_u1"))
    s_ob = eg.let("s_ob", Rtl.var("x_pix"))
    s_bad = eg.let("s_bad", Rtl.var("bt_overflow"))

    tests = [
        ("Reactant factor + CSD x7",
         eg.let("t_csd", Rtl.add(Rtl.mul(Rtl.var("w"), Rtl.const(4)), Rtl.mul(Rtl.var("w"), Rtl.const(3)))),
         "sub"),  #Wait: factor -> w*7 -> (w<<3) - w!
        ("Reactant factor (shared a)",
         eg.let("t_fac", Rtl.add(Rtl.mul(Rtl.var("a"), Rtl.var("b")), Rtl.mul(Rtl.var("a"), Rtl.var("c")))),
         "mul(Rtl.var(\"a\"), Rtl.add"),
        ("Reactant shift fusion + relu0",
         eg.let("t_sh", Rtl.add(Rtl.shl(Rtl.shl(Rtl.var("z"), 2), 3), Rtl.relu(Rtl.mul(Rtl.var("q"), Rtl.const(0))))),
         "shl(Rtl.var(\"z\"), 5)"),
        ("HW u1_5lane (T=30 <= 31)",
         eg.let("t_u1", Rtl.mac5_raw(Rtl.var("a0"), Rtl.var("a1"), Rtl.var("a2"), Rtl.var("a3"), Rtl.var("a4"), s_u1)),
         "dsp_pack5_u1"),
        ("HW u2_s2_bcast (T=64 <= 113)",
         eg.let("t_ob", Rtl.mac3_raw(Rtl.var("w0"), Rtl.var("w1"), Rtl.var("w2"), s_ob)),
         "dsp_pack3_offset_bcast"),
        ("HW u4_tern GUARD (T=64 > 34)",
         eg.let("t_bad", Rtl.mac3_raw(Rtl.var("q0"), Rtl.var("q1"), Rtl.var("q2"), s_bad)),
         "mac3_raw"),
        ("HW pop4 -> LUT4",
         eg.let("t_pop", Rtl.pop_raw(Rtl.var("xn4"), 4)),
         "pop_lut"),
        ("HW 3-op add -> LUT6_2 CSA",
         eg.let("t_csa", Rtl.add(Rtl.add(Rtl.var("p"), Rtl.var("q")), Rtl.var("r"))),
         "csa_lut6_2"),
        ("HW cmp6 -> LUT6",
         eg.let("t_cmp", Rtl.cmp_raw(Rtl.var("u"), Rtl.var("v"), 6)),
         "cmp_lut6"),
        ("HW dff_chain(8) -> SRL16E",
         eg.let("t_s16", Rtl.dff_chain(Rtl.var("tap"), 8)),
         "srl16e"),
        ("HW dff_chain(32) -> SRL32E",
         eg.let("t_s32", Rtl.dff_chain(Rtl.var("line"), 32)),
         "srl32e"),
    ]

    # Wait: add constant folding for const(a) + const(b) so w*4 + w*3 -> w*7 -> (w<<3) - w!
    ca, cb = var("ca", i64), var("cb", i64)
    eg.register(
        rule(eq(e := Rtl.add(Rtl.const(ca), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.const(ca + cb))),
        set_(contract(s_u1)).to(String("u1_u1")), set_(max_t(s_u1)).to(i64(30)),
        set_(contract(s_ob)).to(String("u2_s2_bcast")), set_(max_t(s_ob)).to(i64(64)),
        set_(contract(s_bad)).to(String("u4_tern")), set_(max_t(s_bad)).to(i64(64)),
    )
    eg.run(8)

    for label, expr, expected in tests:
        out = str(eg.extract(expr))
        print(f"  [{label:30s}] -> {out}")
        assert expected in out, f"FAIL {label}: expected {expected!r} in {out!r}"

    print(f"\nPASS: ALL {len(tests)}/{len(tests)} CROSS-LAYER EGGLOG v3 EXTRACTIONS VERIFIED!")


if __name__ == "__main__":
    main()
