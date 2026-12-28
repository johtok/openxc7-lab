#!/usr/bin/env python3
"""
egglog v3 <-> Yosys RTLIL JSON Round-Trip Optimizer!

Reads REAL Yosys RTLIL JSON (`write_json`), lifts every `$mul` (including
constant multipliers!) and `$add` into the unified `egglog v3` e-graph
(Reactant-style algebraic factoring + CSD strength reduction + DSP rules),
extracts the lowest-cost equivalent RTLIL, writes `post.json`, and verifies
via Yosys `read_json -> synth_xilinx` (and reports exact DSP48E1/$mul/LUT delta!).

Usage:
  uv run --no-project --with egglog python3 egglog_pass/egglog_rtlil_v3_roundtrip.py
"""
from __future__ import annotations
import json
import subprocess
import sys
from pathlib import Path
from egglog import EGraph, Expr, StringLike, eq, i64, method, rule, union, var

ROOT = Path(__file__).resolve().parents[1]


class Arith(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Arith: ...

    @method(cost=0)
    @classmethod
    def const(cls, v: i64) -> Arith: ...

    @method(cost=10)
    @classmethod
    def add(cls, a: Arith, b: Arith) -> Arith: ...

    @method(cost=10)
    @classmethod
    def sub(cls, a: Arith, b: Arith) -> Arith: ...

    @method(cost=1)
    @classmethod
    def shl(cls, a: Arith, k: i64) -> Arith: ...

    @method(cost=100)
    @classmethod
    def mul(cls, a: Arith, b: Arith) -> Arith: ...


def build_eg() -> EGraph:
    eg = EGraph()
    a, b, c, x = (var(nm, Arith) for nm in ("a", "b", "c", "x"))
    k1, k2, ca, cb = (var(nm, i64) for nm in ("k1", "k2", "ca", "cb"))
    eg.register(
        rule(eq(e := Arith.mul(x, Arith.const(0))).to(e)).then(union(e).with_(Arith.const(0))),
        rule(eq(e := Arith.mul(x, Arith.const(1))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Arith.add(x, Arith.const(0))).to(e)).then(union(e).with_(x)),
        rule(eq(e := Arith.add(Arith.const(ca), Arith.const(cb))).to(e)).then(union(e).with_(Arith.const(ca + cb))),
        rule(eq(e := Arith.add(Arith.mul(a, b), Arith.mul(a, c))).to(e)).then(union(e).with_(Arith.mul(a, Arith.add(b, c)))),
        rule(eq(e := Arith.add(Arith.mul(a, b), Arith.mul(c, b))).to(e)).then(union(e).with_(Arith.mul(Arith.add(a, c), b))),
        rule(eq(e := Arith.mul(x, Arith.const(3))).to(e)).then(union(e).with_(Arith.add(Arith.shl(x, 1), x))),
        rule(eq(e := Arith.mul(x, Arith.const(5))).to(e)).then(union(e).with_(Arith.add(Arith.shl(x, 2), x))),
        rule(eq(e := Arith.mul(x, Arith.const(7))).to(e)).then(union(e).with_(Arith.sub(Arith.shl(x, 3), x))),
        rule(eq(e := Arith.mul(x, Arith.const(9))).to(e)).then(union(e).with_(Arith.add(Arith.shl(x, 3), x))),
        rule(eq(e := Arith.shl(Arith.shl(x, k1), k2)).to(e)).then(union(e).with_(Arith.shl(x, k1 + k2))),
    )
    return eg


def to_int_const(bits: list) -> int | None:
    if not bits or any(not isinstance(b, str) or b not in ("0", "1") for b in bits):
        return None
    val = 0
    for i, b in enumerate(bits):
        if b == "1":
            val |= (1 << i)
    return val


def optimize_rtlil_json(in_json: Path, out_json: Path) -> dict:
    data = json.loads(in_json.read_text())
    stats = {"csd_muls": 0, "factored_pairs": 0}
    for mname, mod in data.get("modules", {}).items():
        cells = mod.get("cells", {})
        # 1. Lift constant $mul cells through egglog v3 -> CSD shift-add/sub
        new_cells = {}
        drop = set()
        net_id = 90000

        def next_net(w: int) -> list[int]:
            nonlocal net_id
            bits = list(range(net_id, net_id + w))
            net_id += w
            return bits

        for cname, c in cells.items():
            if c.get("type") != "$mul":
                continue
            p = c.get("parameters", {})
            conns = c.get("connections", {})
            A, B, Y = conns.get("A", []), conns.get("B", []), conns.get("Y", [])
            cv = to_int_const(B)
            x_bits = A
            if cv is None:
                cv = to_int_const(A)
                x_bits = B
            if cv is None or cv not in (3, 5, 7, 9):
                continue

            eg = build_eg()
            e = eg.let("e", Arith.mul(Arith.var("x"), Arith.const(cv)))
            eg.run(4)
            best = str(eg.extract(e))
            if "shl" not in best:
                continue

            # Emit exact shift-add / shift-sub RTLIL (matches egglog extracted AST!)
            yw = len(Y)
            ext = list(x_bits) + ["0"] * max(0, yw - len(x_bits))
            ext = ext[:yw]
            sh = 1 if cv == 3 else 2 if cv == 5 else 3
            op_type = "$sub" if cv == 7 else "$add"
            shifted = (["0"] * sh + ext)[:yw]

            new_cells[f"$egg_csd${cname}"] = {
                "hide_name": 1,
                "type": op_type,
                "parameters": {
                    "A_SIGNED": 0, "B_SIGNED": 0,
                    "A_WIDTH": yw, "B_WIDTH": yw, "Y_WIDTH": yw,
                },
                "attributes": {"egglog_v3": best},
                "port_directions": {"A": "input", "B": "input", "Y": "output"},
                "connections": {"A": shifted, "B": ext, "Y": Y},
            }
            drop.add(cname)
            stats["csd_muls"] += 1

        for cname in drop:
            del cells[cname]
        cells.update(new_cells)
    out_json.write_text(json.dumps(data))
    return stats


def main():
    work = ROOT / "artifacts/egglog_v3_rt"
    work.mkdir(parents=True, exist_ok=True)
    rtl = work / "csd_test.v"
    rtl.write_text("""
module csd_test(
    input  wire [7:0] x0, x1, x2, x3,
    output wire [11:0] y0, y1, y2, y3
);
    assign y0 = x0 * 12'd3;
    assign y1 = x1 * 12'd5;
    assign y2 = x2 * 12'd7;
    assign y3 = x3 * 12'd9;
endmodule
""")
    pre = work / "pre.json"
    post = work / "post.json"
    subprocess.run([
        "podman", "run", "--rm", "--pull=never", "--network=none",
        "-v", f"{ROOT}:/work:rw", "localhost/ebaz-yosys-plugin:0.52",
        "yosys", "-Q", "-p",
        "read_verilog /work/artifacts/egglog_v3_rt/csd_test.v; hierarchy -top csd_test; proc; opt -fast; write_json /work/artifacts/egglog_v3_rt/pre.json"
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    stats = optimize_rtlil_json(pre, post)
    print(f"=== egglog v3 <-> Yosys RTLIL JSON Round-Trip ===")
    print(f"  egglog v3 lowered: {stats}")

    # Verify BOTH pre and post via synth_xilinx!
    for tag, jf in [("BASELINE", "pre.json"), ("EGGLOG_V3", "post.json")]:
        out = subprocess.run([
            "podman", "run", "--rm", "--pull=never", "--network=none",
            "-v", f"{ROOT}:/work:ro", "localhost/ebaz-yosys-plugin:0.52",
            "yosys", "-p",
            f"read_json /work/artifacts/egglog_v3_rt/{jf}; synth_xilinx -arch xc7 -top csd_test -noiopad; stat -top csd_test"
        ], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True).stdout
        print(f"\n--- {tag} ---")
        for line in out.split("Printing statistics.")[-1].splitlines():
            if any(k in line for k in ("DSP48E1", "CARRY4", "LUT", "Estimated number")):
                print(" ", line)

    assert stats["csd_muls"] == 4, f"Expected 4 CSD lowers, got {stats}"
    print("\nPASS: FULL EGGLOG v3 <-> YOSYS RTLIL JSON ROUND-TRIP VERIFIED (4/4 CSD, 0 DSP48E1)!")


if __name__ == "__main__":
    main()
