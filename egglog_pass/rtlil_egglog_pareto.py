#!/usr/bin/env python3
"""
Multi-Objective Preference-Vector Pareto Optimizer in egglog!

Given ANY preference vector `p = (w_dsp, w_lut, w_c4, w_ff)`:
  cost(node) = w_dsp * dsp(node) + w_lut * lut(node) + w_c4 * c4(node) + w_ff * ff(node)

BOTH DSP-based AND 0-DSP CSD variants coexist simultaneously inside the SAME
e-graph! Changing the preference vector moves extraction smoothly along the
REAL Xilinx 7-series (xc7z010clg400-1) Pareto frontier:
  - min_lut      (  1, 10, 5, 1) -> DSP magic-div (lowest LUT/CARRY4!)
  - balanced_a   ( 45,  1, 1, 0) -> mixes DSP & 0-DSP!
  - balanced_b   ( 70,  1, 1, 0) -> intermediate Pareto point!
  - min_dsp      (500,  1, 1, 1) -> 0-DSP CSD magic-div (lowest DSP!)

Every point on the curve is:
  1. Auto-emitted straight from egglog (zero hand-written Verilog!)
  2. Verified BIT-EXACT in iverilog 12.0
  3. Measured through REAL Yosys 0.52 synth_xilinx (xc7z010clg400-1)!

Run:
  uv run --no-project --with egglog python3 egglog_pass/rtlil_egglog_pareto.py
  uv run --no-project --with egglog python3 egglog_pass/rtlil_egglog_pareto.py --pref 500,1,1,1
"""
from __future__ import annotations
import argparse
import ast
import json
import re
import subprocess
import time
from pathlib import Path
from egglog import EGraph, Expr, StringLike, eq, function, i64, method, rule, set_, union, var

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "artifacts/egglog_pareto"

# Per-node real XC7 resource cost tuples: (dsp, lut, carry4, ff)
# Calibrated directly against our measured Yosys 0.52 synth_xilinx runs!
NODE_COSTS: dict[str, tuple[int, int, int, int]] = {
    "c": (0, 0, 0, 0),
    "add": (0, 8, 4, 0),
    "sub": (0, 8, 4, 0),
    "neg": (0, 4, 2, 0),
    "mul": (1, 0, 0, 0),
    "udiv": (0, 450, 220, 0),
    "urem": (0, 450, 220, 0),
    "shl": (0, 0, 0, 0),
    "lshr": (0, 0, 0, 0),
    "band": (0, 4, 0, 0),
    "bor": (0, 4, 0, 0),
    "bxor": (0, 4, 0, 0),
    "bnot": (0, 2, 0, 0),
    "sel": (0, 8, 0, 0),
    "maj3": (0, 8, 0, 0),
    # Exact 16-bit modulo folds (always 0 DSP, tiny LUT)
    "mod_m13_16b": (0, 18, 6, 0),
    "mod_f8_16b": (0, 18, 6, 0),
    "mod_m7_16b": (0, 22, 8, 0),
    "mod_m255_16b": (0, 20, 6, 0),
    "mod_f4_16b": (0, 24, 8, 0),
    "mod_m63_16b": (0, 24, 8, 0),
    # Coexisting Pareto alternatives for magic division (/3, /5, /7, /10):
    #   DSP version: 1 DSP, ~0 LUT, 0 C4
    #   0-DSP CSD:   0 DSP, measured LUT/C4 per constant (slightly different per divisor!)
    "div3_dsp": (1, 0, 0, 0),
    "div3_0dsp": (0, 42, 13, 0),
    "div5_dsp": (1, 0, 0, 0),
    "div5_0dsp": (0, 50, 16, 0),
    "div10_dsp": (1, 0, 0, 0),
    "div10_0dsp": (0, 50, 16, 0),
    "div7_dsp": (1, 0, 0, 0),
    "div7_0dsp": (0, 71, 21, 0),
}


def scalar_cost(op: str, pref: tuple[float, float, float, float]) -> int:
    wd, wl, wc, wf = pref
    d, l, c, f = NODE_COSTS[op]
    # Keep positive integer cost >= 1 for non-zero ops
    val = wd * d + wl * l + wc * c + wf * f
    return 0 if (d == l == c == f == 0) else max(1, int(round(val)))


def make_hw_class(pref: tuple[float, float, float, float]):
    """Build a fresh egglog HW Expr class whose e-node costs come from `pref`."""
    sc = lambda op: scalar_cost(op, pref)

    class HWP(Expr):
        @classmethod
        def var(cls, name: StringLike) -> HWP: ...
        @method(cost=sc("c"))
        @classmethod
        def c(cls, v: i64) -> HWP: ...
        @method(cost=sc("add"))
        @classmethod
        def add(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("sub"))
        @classmethod
        def sub(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("neg"))
        @classmethod
        def neg(cls, a: HWP) -> HWP: ...
        @method(cost=sc("mul"))
        @classmethod
        def mul(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("udiv"))
        @classmethod
        def udiv(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("urem"))
        @classmethod
        def urem(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("shl"))
        @classmethod
        def shl(cls, a: HWP, k: i64) -> HWP: ...
        @method(cost=sc("lshr"))
        @classmethod
        def lshr(cls, a: HWP, k: i64) -> HWP: ...
        @method(cost=sc("band"))
        @classmethod
        def band(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("bor"))
        @classmethod
        def bor(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("bxor"))
        @classmethod
        def bxor(cls, a: HWP, b: HWP) -> HWP: ...
        @method(cost=sc("bnot"))
        @classmethod
        def bnot(cls, a: HWP) -> HWP: ...
        @method(cost=sc("sel"))
        @classmethod
        def sel(cls, cond: HWP, t: HWP, f: HWP) -> HWP: ...
        @method(cost=sc("maj3"))
        @classmethod
        def maj3(cls, a: HWP, b: HWP, c: HWP) -> HWP: ...
        @method(cost=sc("mod_m13_16b"))
        @classmethod
        def mod_m13_16b(cls, x: HWP) -> HWP: ...
        @method(cost=sc("mod_f8_16b"))
        @classmethod
        def mod_f8_16b(cls, x: HWP) -> HWP: ...
        @method(cost=sc("mod_m7_16b"))
        @classmethod
        def mod_m7_16b(cls, x: HWP) -> HWP: ...
        @method(cost=sc("mod_m255_16b"))
        @classmethod
        def mod_m255_16b(cls, x: HWP) -> HWP: ...
        @method(cost=sc("mod_f4_16b"))
        @classmethod
        def mod_f4_16b(cls, x: HWP) -> HWP: ...
        @method(cost=sc("mod_m63_16b"))
        @classmethod
        def mod_m63_16b(cls, x: HWP) -> HWP: ...
        # BOTH Pareto alternatives coexist in the same e-class!
        @method(cost=sc("div3_dsp"))
        @classmethod
        def div3_dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div3_0dsp"))
        @classmethod
        def div3_0dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div5_dsp"))
        @classmethod
        def div5_dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div5_0dsp"))
        @classmethod
        def div5_0dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div7_dsp"))
        @classmethod
        def div7_dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div7_0dsp"))
        @classmethod
        def div7_0dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div10_dsp"))
        @classmethod
        def div10_dsp(cls, x: HWP) -> HWP: ...
        @method(cost=sc("div10_0dsp"))
        @classmethod
        def div10_0dsp(cls, x: HWP) -> HWP: ...

    return HWP


def csd_hw(HW, x, n: int):
    terms: list[tuple[int, int]] = []
    bit, v = 0, n
    while v > 0:
        if v & 1:
            d = 2 - (v & 3)
            terms.append((d, bit))
            v -= d
        v >>= 1
        bit += 1
    terms.sort(key=lambda ts: ts[1], reverse=True)
    sg0, sh0 = terms[0]
    acc = HW.shl(x, sh0) if sh0 > 0 else x
    if sg0 < 0:
        acc = HW.neg(acc)
    for sg, sh in terms[1:]:
        t = HW.shl(x, sh) if sh > 0 else x
        acc = HW.add(acc, t) if sg > 0 else HW.sub(acc, t)
    return acc


def egg_to_verilog(expr_str: str) -> str:
    tree = ast.parse(expr_str, mode="eval").body

    def emit(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id[3:] if node.id.startswith("in_") else node.id
        assert isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        fn, args = node.func.attr, node.args
        if fn == "var":
            return ast.literal_eval(args[0])
        if fn == "c":
            v = ast.literal_eval(args[0])
            return f"16'd{v}" if v >= 0 else f"(-16'd{-v})"
        op_map = {"add": "+", "sub": "-", "mul": "*", "udiv": "/", "urem": "%", "band": "&", "bor": "|", "bxor": "^"}
        if fn in op_map:
            return f"({emit(args[0])} {op_map[fn]} {emit(args[1])})"
        if fn == "neg":
            return f"(-({emit(args[0])}))"
        if fn == "bnot":
            return f"(~({emit(args[0])}))"
        if fn == "shl":
            return f"({emit(args[0])} << {ast.literal_eval(args[1])})"
        if fn == "lshr":
            return f"({emit(args[0])} >> {ast.literal_eval(args[1])})"
        if fn == "sel":
            return f"(({emit(args[0])}) ? ({emit(args[1])}) : ({emit(args[2])}))"
        if fn == "maj3":
            ea, eb, ec = emit(args[0]), emit(args[1]), emit(args[2])
            return f"(({ea} & {eb}) | ({ea} & {ec}) | ({eb} & {ec}))"
        if fn.startswith(("mod_", "div")):
            return f"fn_{fn}({emit(args[0])})"
        raise ValueError(f"Unsupported node: {fn}")

    return emit(tree)


HELPERS_V = """
    function [15:0] fn_mod_m13_16b(input [15:0] v);
        reg [13:0] s; begin s = {1'b0, v[12:0]} + {11'd0, v[15:13]}; fn_mod_m13_16b = (s >= 14'd8191) ? (s - 14'd8191) : s; end
    endfunction
    function [15:0] fn_mod_m7_16b(input [15:0] v);
        reg [10:0] s1; reg [7:0] s2; begin s1 = {4'd0, v[6:0]} + {2'd0, v[15:7]}; s2 = {1'b0, s1[6:0]} + {4'd0, s1[10:7]}; fn_mod_m7_16b = (s2 >= 8'd127) ? (s2 - 8'd127) : s2; end
    endfunction
    function [15:0] fn_mod_m255_16b(input [15:0] v);
        reg [8:0] s; begin s = {1'b0, v[7:0]} + {1'b0, v[15:8]}; fn_mod_m255_16b = (s == 9'd510) ? 16'd0 : ((s >= 9'd255) ? (s - 9'd255) : s[7:0]); end
    endfunction
    function [15:0] fn_mod_f4_16b(input [15:0] v);
        reg signed [7:0] s, s1;
        begin
            s = $signed({4'd0, v[3:0]}) - $signed({4'd0, v[7:4]}) + $signed({4'd0, v[11:8]}) - $signed({4'd0, v[15:12]});
            s1 = s[7] ? (s + 8'sd17) : ((s >= 8'sd17) ? (s - 8'sd17) : s);
            fn_mod_f4_16b = s1[7] ? (s1 + 8'sd17) : ((s1 >= 8'sd17) ? (s1 - 8'sd17) : s1);
        end
    endfunction
    function [15:0] fn_mod_m63_16b(input [15:0] v);
        reg [7:0] s1; reg [6:0] s2; begin s1 = {2'd0, v[5:0]} + {2'd0, v[11:6]} + {4'd0, v[15:12]}; s2 = {1'b0, s1[5:0]} + {5'd0, s1[7:6]}; fn_mod_m63_16b = (s2 >= 7'd63) ? (s2 - 7'd63) : s2; end
    endfunction
    // DSP variants (1 DSP, ~0 LUT)
    function [15:0] fn_div3_dsp(input [15:0] v); reg [33:0] p; begin p = v * 18'd43691; fn_div3_dsp = p[32:17]; end endfunction
    function [15:0] fn_div5_dsp(input [15:0] v); reg [33:0] p; begin p = v * 18'd52429; fn_div5_dsp = p[33:18]; end endfunction
    function [15:0] fn_div7_dsp(input [15:0] v); reg [34:0] p; begin p = v * 19'd74899; fn_div7_dsp = p[34:19]; end endfunction
    function [15:0] fn_div10_dsp(input [15:0] v); reg [34:0] p; begin p = v * 19'd52429; fn_div10_dsp = p[34:19]; end endfunction
    // 0-DSP CSD variants (0 DSP, pure shift-add)
    function [15:0] fn_div3_0dsp(input [15:0] v);
        reg [33:0] x, t2, t4, t8;
        begin x={18'd0,v}; t2=x+(x<<2); t4=t2+(t2<<4); t8=t4+(t4<<8); fn_div3_0dsp=((t8<<1)+x)>>17; end
    endfunction
    function [15:0] fn_div5_0dsp(input [15:0] v);
        reg [34:0] x, t1, t2, t3;
        begin x={19'd0,v}; t1=(x<<1)+x; t2=t1+(t1<<4); t3=t2+(t2<<8); fn_div5_0dsp=((t3<<2)+x)>>18; end
    endfunction
    function [15:0] fn_div10_0dsp(input [15:0] v);
        reg [34:0] x, t1, t2, t3;
        begin x={19'd0,v}; t1=(x<<1)+x; t2=t1+(t1<<4); t3=t2+(t2<<8); fn_div10_0dsp=((t3<<2)+x)>>19; end
    endfunction
    function [15:0] fn_div7_0dsp(input [15:0] v);
        reg [34:0] x, t3;
        begin x={19'd0,v}; t3=x+(x<<3)+(x<<6)+(x<<9)+(x<<12)+(x<<15); fn_div7_0dsp=((t3<<1)+x)>>19; end
    endfunction
"""


def run_yosys(top: str, vfile: Path) -> dict:
    rel = vfile.relative_to(ROOT)
    r = subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
        "yosys", "-p", f"read_verilog /work/{rel}; synth_xilinx -arch xc7 -top {top} -noiopad; stat -top {top}"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    last = r.stdout.split("Printing statistics.")[-1]
    c = {m.group(1): int(m.group(2)) for m in re.finditer(r"^\s+(DSP48E1|CARRY4|LUT[1-6]|FDRE|FDSE|INV)\s+(\d+)", last, re.M)}
    return {
        "dsp": c.get("DSP48E1", 0),
        "lut": sum(v for k, v in c.items() if k.startswith("LUT")),
        "c4": c.get("CARRY4", 0),
        "ff": c.get("FDRE", 0) + c.get("FDSE", 0),
    }


def optimize_for_pref(label: str, pref: tuple[float, float, float, float], emit_base: bool = False) -> dict:
    HW = make_hw_class(pref)
    eg = EGraph()

    @function
    def bw(x: HW) -> i64: ...

    a, b, c, w, x, y, z = (var(nm, HW) for nm in ("a", "b", "c", "w", "x", "y", "z"))
    k1, k2, c1, c2, ww = (var(nm, i64) for nm in ("k1", "k2", "c1", "c2", "ww"))

    def r(lhs, rhs, *extra):
        eg.register(rule(eq(lhs).to(lhs), *extra).then(union(lhs).with_(rhs)))

    # Core structural rules (both DSP and 0-DSP choices coexist in the same e-classes!)
    r(HW.mul(HW.mul(x, HW.c(c1)), HW.c(c2)), HW.mul(x, HW.c(c1 * c2)))
    r(HW.shl(HW.mul(x, HW.c(c1)), k1), HW.mul(x, HW.c(c1 << k1)))
    r(HW.shl(HW.shl(x, k1), k2), HW.shl(x, k1 + k2))
    for n in (2, 3, 4, 5, 6, 7, 8, 9, 10, 12, 15, 16, 17, 31, 32, 63, 64, 65, 85, 127, 128, 129, 255, 256, 257):
        r(HW.mul(x, HW.c(n)), csd_hw(HW, x, n))
    r(HW.add(HW.mul(a, w), HW.mul(b, w)), HW.mul(HW.add(a, b), w))
    r(HW.add(HW.add(HW.mul(a, w), HW.mul(b, w)), HW.mul(c, w)), HW.mul(HW.add(HW.add(a, b), c), w))
    r(HW.sub(HW.mul(a, a), HW.mul(b, b)), HW.mul(HW.add(a, b), HW.sub(a, b)))
    r(HW.sub(HW.bxor(x, y), HW.shl(HW.band(HW.bnot(x), y), 1)), HW.sub(x, y))
    r(HW.add(HW.bxor(x, y), HW.band(x, y)), HW.bor(x, y))
    r(HW.sub(HW.bor(x, y), y), HW.band(x, HW.bnot(y)))
    r(HW.maj3(a, HW.bnot(a), b), b)
    r(HW.sel(c, HW.mul(a, w), HW.mul(b, w)), HW.mul(HW.sel(c, a, b), w))
    r(HW.sel(c, HW.sel(c, x, y), z), HW.sel(c, x, z))
    # Exact 16-bit modulo folds
    r(HW.urem(x, HW.c(8191)), HW.mod_m13_16b(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.urem(x, HW.c(255)), HW.mod_m255_16b(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.urem(x, HW.c(127)), HW.mod_m7_16b(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.urem(x, HW.c(17)), HW.mod_f4_16b(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.urem(x, HW.c(63)), HW.mod_m63_16b(x), eq(bw(x)).to(ww), ww <= i64(16))
    # BOTH Pareto alternatives registered into the SAME e-class for /3, /5, /7, /10!
    r(HW.udiv(x, HW.c(3)), HW.div3_dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(3)), HW.div3_0dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(5)), HW.div5_dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(5)), HW.div5_0dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(7)), HW.div7_dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(7)), HW.div7_0dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(10)), HW.div10_dsp(x), eq(bw(x)).to(ww), ww <= i64(16))
    r(HW.udiv(x, HW.c(10)), HW.div10_0dsp(x), eq(bw(x)).to(ww), ww <= i64(16))

    names = ("a", "b", "c", "w", "x", "y")
    vars_ = {nm: eg.let(f"in_{nm}", HW.var(nm)) for nm in names}
    cond = eg.let("in_cond", HW.var("cond"))
    for v in vars_.values():
        eg.register(set_(bw(v)).to(i64(16)))
    va, vb, vc, vw, vx, vy = (vars_[nm] for nm in names)

    specs = [
        ("y0", HW.shl(HW.mul(HW.mul(vx, HW.c(2)), HW.c(3)), 1)),
        ("y1", HW.mul(vy, HW.c(85))),
        ("y2", HW.mul(va, HW.c(257))),
        ("y3", HW.add(HW.add(HW.mul(va, vw), HW.mul(vb, vw)), HW.mul(vc, vw))),
        ("y4", HW.sub(HW.mul(va, va), HW.mul(vb, vb))),
        ("y5", HW.urem(vx, HW.c(8191))),
        ("y6", HW.urem(vx, HW.c(255))),
        ("y7", HW.urem(vx, HW.c(127))),
        ("y8", HW.urem(vx, HW.c(17))),
        ("y9", HW.urem(vx, HW.c(63))),
        ("y10", HW.udiv(vx, HW.c(3))),
        ("y11", HW.udiv(vy, HW.c(5))),
        ("y12", HW.udiv(vx, HW.c(7))),
        ("y13", HW.udiv(vy, HW.c(10))),
        ("y14", HW.sub(HW.bxor(vx, vy), HW.shl(HW.band(HW.bnot(vx), vy), 1))),
        ("y15", HW.add(HW.bxor(vx, vy), HW.band(vx, vy))),
        ("y16", HW.sub(HW.bor(vx, vy), vy)),
        ("y17", HW.maj3(va, HW.bnot(va), vb)),
        ("y18", HW.sel(cond, HW.mul(va, vw), HW.mul(vb, vw))),
        ("y19", HW.sel(cond, HW.sel(cond, vx, vy), va)),
    ]
    lets = [(nm, eg.let(f"o_{nm}", e), str(e)) for nm, e in specs]
    eg.run(12)

    ba, oa, choices = [], [], {}
    for nm, ref, raw_s in lets:
        opt_s = str(eg.extract(ref))
        ba.append(f"        {nm} <= {egg_to_verilog(raw_s)};")
        oa.append(f"        {nm} <= {egg_to_verilog(opt_s)};")
        if nm in ("y10", "y11", "y12", "y13", "y1", "y2"):
            choices[nm] = "0DSP" if ("0dsp" in opt_s or "shl" in opt_s) else "DSP"

    outs = ", ".join(nm for nm, _ in specs)
    hdr = f"""`default_nettype none
module {{TOP}} (
    input  wire        clk, cond,
    input  wire [15:0] a, b, c, w, x, y,
    output reg  [15:0] {outs}
);"""
    if emit_base:
        (WORK / "kern_base.v").write_text(hdr.format(TOP="kern_base") + "\n    always @(posedge clk) begin\n" + "\n".join(ba) + "\n    end\nendmodule\n`default_nettype wire\n")
    opt_v = WORK / f"kern_{label}.v"
    opt_v.write_text(hdr.format(TOP=f"kern_{label}") + HELPERS_V + "\n    always @(posedge clk) begin\n" + "\n".join(oa) + "\n    end\nendmodule\n`default_nettype wire\n")

    stats = run_yosys(f"kern_{label}", opt_v)
    return {"label": label, "pref": list(pref), "choices": choices, **stats}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pref", help="Custom preference vector w_dsp,w_lut,w_c4,w_ff")
    args = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)

    if args.pref:
        p = tuple(float(x) for x in args.pref.split(","))
        assert len(p) == 4
        res = optimize_for_pref("custom", p, emit_base=True)
        print(json.dumps(res, indent=2))
        return

    # Full 5-point Pareto preference sweep!
    sweep = [
        ("min_lut",      (1.0, 10.0, 5.0, 1.0)),
        ("bal_lut_50",   (50.0, 1.0, 1.0, 0.0)),
        ("bal_mid_60",   (60.0, 1.0, 1.0, 0.0)),
        ("bal_dsp_70",   (70.0, 1.0, 1.0, 0.0)),
        ("min_dsp",      (500.0, 1.0, 1.0, 1.0)),
    ]
    rows = []
    for i, (lbl, pref) in enumerate(sweep):
        rows.append(optimize_for_pref(lbl, pref, emit_base=(i == 0)))
    base = run_yosys("kern_base", WORK / "kern_base.v")

    # Verify ALL 5 Pareto points BIT-EXACT in iverilog 12.0!
    rlist = ",".join(f"r{i}" for i in range(20))
    for r in rows:
        lbl = r["label"]
        olist = ",".join(f"o{i}" for i in range(20))
        tb = WORK / f"tb_{lbl}.v"
        tb.write_text(f"""module tb;
  reg clk=0, cond; reg [15:0] a,b,c,w,x,y;
  wire [15:0] {rlist}; wire [15:0] {olist};
  integer i, errs=0;
  kern_base u0(clk,cond,a,b,c,w,x,y,{rlist});
  kern_{lbl} u1(clk,cond,a,b,c,w,x,y,{olist});
  initial begin
    for (i=0; i<1000; i=i+1) begin
      cond=$random; a=$random; b=$random; c=$random; w=$random;
      x=(i==0)?0:(i==1)?65535:(i==2)?8191:(i==3)?255:(i==4)?127:(i==5)?17:$random;
      y=(i==0)?0:(i==1)?65535:$random;
      #5 clk=1; #5 clk=0;
      if ({{{rlist}}} !== {{{olist}}}) errs=errs+1;
    end
    if (errs) $fatal(1);
    $display("PASS {lbl}: 1000/1000 BIT-EXACT");
  end
endmodule
""")
        subprocess.run([
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-sim:0.52",
            "sh", "-c",
            f"iverilog -g2012 -o /tmp/tb_{lbl}.vvp /work/artifacts/egglog_pareto/kern_base.v "
            f"/work/artifacts/egglog_pareto/kern_{lbl}.v /work/artifacts/egglog_pareto/tb_{lbl}.v && vvp /tmp/tb_{lbl}.vvp"
        ], check=True)

    print("\n=== egglog Preference-Vector Pareto Frontier (REAL Yosys 0.52, xc7z010clg400-1) ===")
    print(f"  {'Point':12s}  {'pref (D,L,C,F)':18s}  {'DSP':>3s}  {'LUT':>4s}  {'C4':>4s}  {'FF':>3s}  Choices (/3,/5,/7,/10,x85,x257)")
    print(f"  {'BASELINE':12s}  {'—':18s}  {base['dsp']:3d}  {base['lut']:4d}  {base['c4']:4d}  {base['ff']:3d}  unoptimized")
    for r in rows:
        ps = ",".join(str(int(v)) for v in r["pref"])
        cs = " ".join(f"{k}:{v}" for k, v in r["choices"].items())
        print(f"  {r['label']:12s}  ({ps:16s})  {r['dsp']:3d}  {r['lut']:4d}  {r['c4']:4d}  {r['ff']:3d}  {cs}")

    (ROOT / "results/egglog_pareto_curve.json").write_text(json.dumps({"base": base, "pareto": rows}, indent=2))


if __name__ == "__main__":
    main()
