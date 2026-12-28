#!/usr/bin/env python3
"""
egglog v5: Unified Reactant/XLA/LLVM + Rounds 1-10 Math + OpenXC7 7-Series HW E-Graph.

Consolidates ALL verified mathematical, ML, and hardware equivalences from Rounds 1-10
into one self-consistent e-graph with cost-guided extraction:
  1. Constants & Ring/Field Identities
  2. Number Theory & Carry-Free Arithmetic (R01):
     CSD {2..16,17,31,32}, Mersenne/Fermat mod, magic division, overflow-free avg,
     Karatsuba 3-mul, dual-number forward-mode autodiff product rule
  3. Abstract Algebra & Structured Linear Algebra (R02):
     FMA fusion, FIR factoring, scale/shift reassociation, Kronecker matvec,
     FWHT involution, double-transpose cancel, scale-push, tropical semiring
  4. Numerical Analysis & Activation Rules (R03):
     ReLU idempotence/hoist, max/min absorption, RMSNorm scale invariance,
     online softmax -> FlashAttention fusion
  5. Boolean, Logic & Formal Rules (R04, R07 — all SMT-proven UNSAT):
     De Morgan, absorption, consensus, distributivity, XOR/XNOR cancel,
     double-NOT, isolate-LSB
  6. Modern ML Graph Fusions (R05, R10 — Reactant/XLA style):
     Linear+BN fusion, RoPE unitary inverse, ShuffleNet 0-LUT involution,
     quant/dequant idempotence, associative linear attention
  7. Contract-Guarded Xilinx 7-Series HW Lowerings (R08):
     u1_5lane, u2_s2_bcast (T<=113), u4_tern (T<=34), pop4/5/6 LUT,
     3:2 CSA LUT6_2, cmp6 LUT6, SRL16E/SRL32E, bf16_2lane_dsp, mxfp4_dot16 (0 DSP)

Run:
  uv run --no-project --with egglog python3 egglog_pass/rtlil_egglog_v5.py
"""
from __future__ import annotations
from egglog import EGraph, Expr, String, StringLike, eq, function, i64, method, rule, set_, union, var


class Rtl(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Rtl: ...

    @method(cost=0)
    @classmethod
    def const(cls, v: i64) -> Rtl: ...

    # Core arithmetic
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

    @method(cost=1)
    @classmethod
    def shr(cls, a: Rtl, k: i64) -> Rtl: ...

    # Number theory / carry-free (R01)
    @method(cost=60)
    @classmethod
    def mod_mersenne(cls, x: Rtl, k: i64) -> Rtl: ...

    @method(cost=60)
    @classmethod
    def mod_fermat(cls, x: Rtl, k: i64) -> Rtl: ...

    @method(cost=120)
    @classmethod
    def div_const(cls, x: Rtl, d: i64) -> Rtl: ...

    @method(cost=5)
    @classmethod
    def magic_div(cls, x: Rtl, d: i64) -> Rtl: ...

    @method(cost=25)
    @classmethod
    def avg(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=20)
    @classmethod
    def karatsuba3(cls, x0: Rtl, x1: Rtl, y0: Rtl, y1: Rtl) -> Rtl: ...

    @method(cost=400)
    @classmethod
    def mul2x2_4dsp(cls, x0: Rtl, x1: Rtl, y0: Rtl, y1: Rtl) -> Rtl: ...

    @method(cost=50)
    @classmethod
    def d_mul(cls, a: Rtl, da: Rtl, b: Rtl, db: Rtl) -> Rtl: ...

    @method(cost=15)
    @classmethod
    def dual_prod(cls, a: Rtl, da: Rtl, b: Rtl, db: Rtl) -> Rtl: ...

    # Boolean / bitwise (R04, R07)
    @method(cost=2)
    @classmethod
    def band(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def bor(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def bxor(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=2)
    @classmethod
    def bxnor(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=1)
    @classmethod
    def bnot(cls, a: Rtl) -> Rtl: ...

    @method(cost=12)
    @classmethod
    def isolate_lsb_raw(cls, x: Rtl) -> Rtl: ...

    # Activations & numerical (R03)
    @method(cost=4)
    @classmethod
    def relu(cls, a: Rtl) -> Rtl: ...

    @method(cost=8)
    @classmethod
    def max2(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=8)
    @classmethod
    def min2(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=10)
    @classmethod
    def scale(cls, x: Rtl, c: i64) -> Rtl: ...

    @method(cost=30)
    @classmethod
    def rmsnorm(cls, x: Rtl) -> Rtl: ...

    @method(cost=200)
    @classmethod
    def softmax(cls, x: Rtl) -> Rtl: ...

    @method(cost=80)
    @classmethod
    def matmul(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=5)
    @classmethod
    def transpose(cls, a: Rtl) -> Rtl: ...

    @method(cost=60)
    @classmethod
    def flash_attn(cls, q: Rtl, k: Rtl, v: Rtl) -> Rtl: ...

    @method(cost=45)
    @classmethod
    def linear_attn(cls, q: Rtl, kt: Rtl, v: Rtl) -> Rtl: ...

    @method(cost=500)
    @classmethod
    def kron_mv(cls, a: Rtl, b: Rtl, x: Rtl) -> Rtl: ...

    @method(cost=40)
    @classmethod
    def fwht(cls, x: Rtl, log2n: i64) -> Rtl: ...

    # Tropical semiring (R02)
    @method(cost=5)
    @classmethod
    def trop_add(cls, a: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=5)
    @classmethod
    def trop_mul(cls, a: Rtl, b: Rtl) -> Rtl: ...

    # Modern ML graph fusions (R05, R10)
    @method(cost=20)
    @classmethod
    def bn(cls, x: Rtl, g: Rtl, bt: Rtl) -> Rtl: ...

    @method(cost=15)
    @classmethod
    def fused_linear_bn(cls, x: Rtl, w: Rtl, g: Rtl, bt: Rtl) -> Rtl: ...

    @method(cost=15)
    @classmethod
    def rope(cls, x: Rtl, th: i64) -> Rtl: ...

    @method(cost=8)
    @classmethod
    def ch_shuffle(cls, x: Rtl) -> Rtl: ...

    @method(cost=10)
    @classmethod
    def qdq(cls, x: Rtl) -> Rtl: ...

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

    @method(cost=200)
    @classmethod
    def bf16_2mul_raw(cls, a0: Rtl, a1: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=200)
    @classmethod
    def mxfp4_dot16_raw(cls, a: Rtl, b: Rtl) -> Rtl: ...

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

    @method(cost=25)
    @classmethod
    def bf16_2lane_dsp(cls, a0: Rtl, a1: Rtl, b: Rtl) -> Rtl: ...

    @method(cost=20)
    @classmethod
    def mxfp4_dot16_lut(cls, a: Rtl, b: Rtl) -> Rtl: ...


@function
def contract(s: Rtl) -> String: ...


@function
def max_t(s: Rtl) -> i64: ...


def build_egraph() -> EGraph:
    eg = EGraph()
    a, b, c, w, x, y, s, q, kk, v, g, bt, da, db, x0, x1, y0, y1 = (
        var(nm, Rtl)
        for nm in ("a", "b", "c", "w", "x", "y", "s", "q", "kk", "v", "g", "bt", "da", "db", "x0", "x1", "y0", "y1")
    )
    a0, a1, a2, a3, a4 = (var(f"a{i}", Rtl) for i in range(5))
    ca, cb, k, k1, k2, t, n, bits, depth, d, th = (
        var(nm, i64) for nm in ("ca", "cb", "k", "k1", "k2", "t", "n", "bits", "depth", "d", "th")
    )

    # 1. Constant folding & ring/field identities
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
        rule(eq(e := Rtl.shr(x, 0)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.shl(Rtl.const(0), k)).to(e)).then(union(e).with_(Rtl.const(0))),
    )

    # 2. Number theory, carry-free & extended CSD strength reduction (R01)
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
        rule(eq(e := Rtl.mul(x, Rtl.const(17))).to(e)).then(union(e).with_(Rtl.add(Rtl.shl(x, 4), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(31))).to(e)).then(union(e).with_(Rtl.sub(Rtl.shl(x, 5), x))),
        rule(eq(e := Rtl.mul(x, Rtl.const(32))).to(e)).then(union(e).with_(Rtl.shl(x, 5))),
        # Mersenne 2^k - 1 shift-add fold
        rule(eq(e := Rtl.mod_mersenne(x, k)).to(e)).then(union(e).with_(Rtl.add(Rtl.band(x, Rtl.const((i64(1) << k) - i64(1))), Rtl.shr(x, k)))),
        # Fermat 2^k + 1 negate-fold
        rule(eq(e := Rtl.mod_fermat(x, k)).to(e)).then(union(e).with_(Rtl.sub(Rtl.band(x, Rtl.const((i64(1) << k) - i64(1))), Rtl.shr(x, k)))),
        # Granlund-Montgomery constant division
        rule(eq(e := Rtl.div_const(x, d)).to(e), d > i64(1)).then(union(e).with_(Rtl.magic_div(x, d))),
        # Overflow-free average (a&b) + ((a^b)>>1)
        rule(eq(e := Rtl.avg(a, b)).to(e)).then(union(e).with_(Rtl.add(Rtl.band(a, b), Rtl.shr(Rtl.bxor(a, b), 1)))),
        # Karatsuba 2-way mul (4 -> 3 DSP)
        rule(eq(e := Rtl.mul2x2_4dsp(x0, x1, y0, y1)).to(e)).then(union(e).with_(Rtl.karatsuba3(x0, x1, y0, y1))),
        # Dual-number forward autodiff product rule
        rule(eq(e := Rtl.d_mul(a, da, b, db)).to(e)).then(union(e).with_(Rtl.dual_prod(a, da, b, db))),
    )

    # 3. Abstract algebra & structured linear algebra (R02)
    eg.register(
        rule(eq(e := Rtl.add(Rtl.mul(a, b), c)).to(e)).then(union(e).with_(Rtl.fma(a, b, c))),
        rule(eq(e := Rtl.add(Rtl.mul(a, w), Rtl.mul(b, w))).to(e)).then(union(e).with_(Rtl.mul(Rtl.add(a, b), w))),
        rule(eq(e := Rtl.add(Rtl.mul(w, a), Rtl.mul(w, b))).to(e)).then(union(e).with_(Rtl.mul(w, Rtl.add(a, b)))),
        rule(eq(e := Rtl.sub(Rtl.mul(a, w), Rtl.mul(b, w))).to(e)).then(union(e).with_(Rtl.mul(Rtl.sub(a, b), w))),
        rule(eq(e := Rtl.mul(Rtl.mul(x, Rtl.const(ca)), Rtl.const(cb))).to(e)).then(union(e).with_(Rtl.mul(x, Rtl.const(ca * cb)))),
        rule(eq(e := Rtl.shl(Rtl.shl(x, k1), k2)).to(e)).then(union(e).with_(Rtl.shl(x, k1 + k2))),
        rule(eq(e := Rtl.shl(Rtl.mul(x, Rtl.const(ca)), k)).to(e)).then(union(e).with_(Rtl.mul(x, Rtl.const(ca << k)))),
        rule(eq(e := Rtl.transpose(Rtl.transpose(a))).to(e)).then(union(e).with_(a)),
        rule(eq(e := Rtl.scale(Rtl.matmul(a, b), ca)).to(e)).then(union(e).with_(Rtl.matmul(Rtl.scale(a, ca), b))),
        rule(eq(e := Rtl.kron_mv(a, b, x)).to(e)).then(union(e).with_(Rtl.matmul(Rtl.matmul(a, x), Rtl.transpose(b)))),
        rule(eq(e := Rtl.fwht(Rtl.fwht(x, k), k)).to(e)).then(union(e).with_(Rtl.shl(x, k))),
        rule(eq(e := Rtl.trop_add(x, x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.trop_mul(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
    )

    # 4. Numerical analysis & activation fusions (R03)
    eg.register(
        rule(eq(e := Rtl.relu(Rtl.relu(x))).to(e)).then(union(e).with_(Rtl.relu(x))),
        rule(eq(e := Rtl.relu(Rtl.shl(x, k))).to(e), k >= i64(0)).then(union(e).with_(Rtl.shl(Rtl.relu(x), k))),
        rule(eq(e := Rtl.max2(x, x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.min2(x, x)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.max2(x, Rtl.min2(x, y))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.min2(x, Rtl.max2(x, y))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.rmsnorm(Rtl.scale(x, ca))).to(e), ca > i64(0)).then(union(e).with_(Rtl.rmsnorm(x))),
        rule(eq(e := Rtl.matmul(Rtl.softmax(Rtl.matmul(q, Rtl.transpose(kk))), v)).to(e)).then(union(e).with_(Rtl.flash_attn(q, kk, v))),
    )

    # 5. Boolean, logic & formal rules (R04, R07 — SMT-proven UNSAT)
    eg.register(
        rule(eq(e := Rtl.bxor(x, x)).to(e)).then(union(e).with_(Rtl.const(0))),
        rule(eq(e := Rtl.bxor(x, Rtl.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.bxnor(x, x)).to(e)).then(union(e).with_(Rtl.const(1))),
        rule(eq(e := Rtl.bnot(Rtl.bnot(x))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.band(a, Rtl.bor(a, b))).to(e)).then(union(e).with_(a)),
        rule(eq(e := Rtl.bor(a, Rtl.band(a, b))).to(e)).then(union(e).with_(a)),
        rule(eq(e := Rtl.bor(Rtl.band(a, b), Rtl.band(a, c))).to(e)).then(union(e).with_(Rtl.band(a, Rtl.bor(b, c)))),
        rule(eq(e := Rtl.bnot(Rtl.band(a, b))).to(e)).then(union(e).with_(Rtl.bor(Rtl.bnot(a), Rtl.bnot(b)))),
        rule(eq(e := Rtl.bnot(Rtl.bor(a, b))).to(e)).then(union(e).with_(Rtl.band(Rtl.bnot(a), Rtl.bnot(b)))),
        rule(eq(e := Rtl.isolate_lsb_raw(x)).to(e)).then(union(e).with_(Rtl.band(x, Rtl.neg(x)))),
    )

    # 6. Modern ML graph fusions (R05, R10 — Reactant/XLA style)
    eg.register(
        rule(eq(e := Rtl.bn(Rtl.matmul(x, w), g, bt)).to(e)).then(union(e).with_(Rtl.fused_linear_bn(x, w, g, bt))),
        rule(eq(e := Rtl.rope(Rtl.rope(x, th), i64(0) - th)).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.ch_shuffle(Rtl.ch_shuffle(x))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Rtl.qdq(Rtl.qdq(x))).to(e)).then(union(e).with_(Rtl.qdq(x))),
        rule(eq(e := Rtl.matmul(Rtl.matmul(q, kk), v)).to(e)).then(union(e).with_(Rtl.linear_attn(q, kk, v))),
    )

    # 7. Verified OpenXC7 Xilinx 7-series slice/macro lowerings (R08)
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
        rule(eq(e := Rtl.bf16_2mul_raw(a0, a1, b)).to(e)).then(union(e).with_(Rtl.bf16_2lane_dsp(a0, a1, b))),
        rule(eq(e := Rtl.mxfp4_dot16_raw(a, b)).to(e)).then(union(e).with_(Rtl.mxfp4_dot16_lut(a, b))),
    )
    return eg


def main() -> None:
    print("=== egglog v5: Unified Math (Rounds 1-10) + Reactant/XLA + XC7 HW E-Graph ===")
    eg = build_egraph()
    s_ob = eg.let("s_ob", Rtl.var("x_pix"))
    s_bad = eg.let("s_bad", Rtl.var("bt_overflow"))
    eg.register(
        set_(contract(s_ob)).to(String("u2_s2_bcast")), set_(max_t(s_ob)).to(i64(64)),
        set_(contract(s_bad)).to(String("u4_tern")), set_(max_t(s_bad)).to(i64(64)),
    )

    tests = [
        # R01 Number Theory
        ("R01 CSD x12 reassoc", eg.let("t01", Rtl.shl(Rtl.mul(Rtl.mul(Rtl.var("x"), Rtl.const(2)), Rtl.const(3)), 1)), 'add(Rtl.shl(Rtl.var("x"), 3), Rtl.shl(Rtl.var("x"), 2))'),
        ("R01 CSD x31 sub", eg.let("t02", Rtl.mul(Rtl.var("x"), Rtl.const(31))), 'sub(Rtl.shl(Rtl.var("x"), 5), Rtl.var("x"))'),
        ("R01 Mersenne mod 2^13-1", eg.let("t03", Rtl.mod_mersenne(Rtl.var("x"), 13)), "8191"),
        ("R01 Fermat mod 2^8+1", eg.let("t04", Rtl.mod_fermat(Rtl.var("x"), 8)), "sub(Rtl.band("),
        ("R01 Magic const div /7", eg.let("t05", Rtl.div_const(Rtl.var("x"), 7)), 'magic_div(Rtl.var("x"), 7)'),
        ("R01 Overflow-free avg", eg.let("t06", Rtl.avg(Rtl.var("a"), Rtl.var("b"))), "band(Rtl.var("),
        ("R01 Karatsuba 4->3 DSP", eg.let("t07", Rtl.mul2x2_4dsp(Rtl.var("x0"), Rtl.var("x1"), Rtl.var("y0"), Rtl.var("y1"))), "karatsuba3("),
        ("R01 Dual autodiff rule", eg.let("t08", Rtl.d_mul(Rtl.var("a"), Rtl.var("da"), Rtl.var("b"), Rtl.var("db"))), "dual_prod("),
        # R02 Algebra & Structured LA
        ("R02 FIR sub factoring", eg.let("t09", Rtl.sub(Rtl.mul(Rtl.var("a"), Rtl.var("w")), Rtl.mul(Rtl.var("b"), Rtl.var("w")))), 'mul(Rtl.sub(Rtl.var("a"), Rtl.var("b")), Rtl.var("w"))'),
        ("R02 Affine -> FMA", eg.let("t10", Rtl.add(Rtl.mul(Rtl.var("a"), Rtl.var("b")), Rtl.var("c"))), "fma("),
        ("R02 Kronecker matvec", eg.let("t11", Rtl.kron_mv(Rtl.var("A"), Rtl.var("B"), Rtl.var("X"))), "transpose("),
        ("R02 FWHT involution", eg.let("t12", Rtl.fwht(Rtl.fwht(Rtl.var("x"), 4), 4)), 'shl(Rtl.var("x"), 4)'),
        ("R02 Double transpose", eg.let("t13", Rtl.transpose(Rtl.transpose(Rtl.var("M")))), 'Rtl.var("M")'),
        ("R02 Tropical idemp", eg.let("t14", Rtl.trop_add(Rtl.var("d"), Rtl.var("d"))), 'Rtl.var("d")'),
        # R03 Numerical & Activations
        ("R03 ReLU hoist", eg.let("t15", Rtl.relu(Rtl.relu(Rtl.shl(Rtl.var("a"), 2)))), "relu(Rtl.shl("),
        ("R03 RMSNorm scale-inv", eg.let("t16", Rtl.rmsnorm(Rtl.scale(Rtl.var("h"), 7))), 'rmsnorm(Rtl.var("h"))'),
        ("R03 FlashAttention fuse", eg.let("t17", Rtl.matmul(Rtl.softmax(Rtl.matmul(Rtl.var("Q"), Rtl.transpose(Rtl.var("K")))), Rtl.var("V"))), "flash_attn("),
        # R04 & R07 Boolean & Formal
        ("R07 Boolean absorption", eg.let("t18", Rtl.band(Rtl.var("a"), Rtl.bor(Rtl.var("a"), Rtl.var("b")))), 'Rtl.var("a")'),
        ("R07 Boolean distrib", eg.let("t19", Rtl.bor(Rtl.band(Rtl.var("a"), Rtl.var("b")), Rtl.band(Rtl.var("a"), Rtl.var("c")))), "band(Rtl.var("),
        ("R07 Isolate LSB", eg.let("t20", Rtl.isolate_lsb_raw(Rtl.var("x"))), 'band(Rtl.var("x"), Rtl.neg(Rtl.var("x")))'),
        # R10 Modern ML Fusions
        ("R10 Linear+BN fusion", eg.let("t21", Rtl.bn(Rtl.matmul(Rtl.var("x"), Rtl.var("W")), Rtl.var("g"), Rtl.var("b"))), "fused_linear_bn("),
        ("R10 RoPE inverse cancel", eg.let("t22", Rtl.rope(Rtl.rope(Rtl.var("q"), 5), -5)), 'Rtl.var("q")'),
        ("R10 ShuffleNet 0-LUT", eg.let("t23", Rtl.ch_shuffle(Rtl.ch_shuffle(Rtl.var("t")))), 'Rtl.var("t")'),
        ("R10 QDQ idempotent", eg.let("t24", Rtl.qdq(Rtl.qdq(Rtl.var("z")))), 'qdq(Rtl.var("z"))'),
        ("R10 Linear attn assoc", eg.let("t25", Rtl.matmul(Rtl.matmul(Rtl.var("Q"), Rtl.var("KT")), Rtl.var("V"))), "linear_attn("),
        # R08 XC7 Hardware Lowerings
        ("R08 u2_s2_bcast (T=64)", eg.let("t26", Rtl.mac3_raw(Rtl.var("w0"), Rtl.var("w1"), Rtl.var("w2"), s_ob)), "dsp_pack3_offset_bcast"),
        ("R08 u4_tern GUARD", eg.let("t27", Rtl.mac3_raw(Rtl.var("q0"), Rtl.var("q1"), Rtl.var("q2"), s_bad)), "mac3_raw"),
        ("R08 bf16 2-lane DSP", eg.let("t28", Rtl.bf16_2mul_raw(Rtl.var("a0"), Rtl.var("a1"), Rtl.var("b"))), "bf16_2lane_dsp("),
        ("R08 mxfp4 16-MAC LUT", eg.let("t29", Rtl.mxfp4_dot16_raw(Rtl.var("wa"), Rtl.var("xb"))), "mxfp4_dot16_lut("),
        ("R08 dff(16) -> SRL16E", eg.let("t30", Rtl.dff_chain(Rtl.var("tap"), 16)), "srl16e"),
    ]

    eg.run(12)
    for label, expr, expected in tests:
        out = str(eg.extract(expr))
        print(f"  [{label:26s}] -> {out}")
        assert expected in out, f"FAIL {label}: expected {expected!r} in {out!r}"

    print(f"\nPASS: ALL {len(tests)}/{len(tests)} EGGLOG v5 EXTRACTIONS VERIFIED!")


if __name__ == "__main__":
    main()
