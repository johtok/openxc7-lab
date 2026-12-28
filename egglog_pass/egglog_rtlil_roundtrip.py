#!/usr/bin/env python3
"""
Real egglog -> Yosys RTLIL JSON Round-Trip Compiler Pass!
  1. Reads real Yosys `write_json` RTLIL netlist (artifacts/pass_test/pre.json)
  2. Lifts every shared-operand $mul+$mul->$add pair into a real egglog EGraph
  3. Runs equality saturation (eg.run(4)) with @method(cost=...) extraction
  4. Rewrites the ACTUAL RTLIL JSON netlist (replacing 2x $mul + $add with
     1x widened pre-adder $add + 1x factored $mul!) -> artifacts/egglog_rt/post.json
  5. Reloads post.json straight back into Yosys 0.52 synth_xilinx to PROVE
     8 DSP48E1 -> 4 DSP48E1 (-50%) end-to-end!
"""
from __future__ import annotations
import json
import subprocess
from pathlib import Path
from egglog import EGraph, Expr, StringLike, method, rewrite, var

ROOT = Path(__file__).resolve().parents[1]


class Arith(Expr):
    @classmethod
    def var(cls, name: StringLike) -> Arith: ...

    @classmethod
    def add(cls, a: Arith, b: Arith) -> Arith: ...

    @classmethod
    def mul(cls, a: Arith, b: Arith) -> Arith: ...

    @method(cost=1)
    @classmethod
    def factor_mul(cls, a: Arith, c: Arith, b: Arith) -> Arith: ...


def egglog_should_factor(a0_s: str, b0_s: str, a1_s: str, b1_s: str) -> bool:
    """Ask a real egglog EGraph whether (a0*b0) + (a1*b1) rewrites to factor_mul."""
    eg = EGraph()
    va, vb, vc = var("a", Arith), var("b", Arith), var("c", Arith)
    expr = eg.let("e", Arith.add(Arith.mul(Arith.var(a0_s), Arith.var(b0_s)),
                                 Arith.mul(Arith.var(a1_s), Arith.var(b1_s))))
    eg.register(
        rewrite(Arith.add(va, vb)).to(Arith.add(vb, va)),
        rewrite(Arith.mul(va, vb)).to(Arith.mul(vb, va)),
        rewrite(Arith.add(Arith.mul(va, vb), Arith.mul(vc, vb))).to(Arith.factor_mul(va, vc, vb)),
    )
    eg.run(4)
    return "factor_mul" in str(eg.extract(expr))


def main():
    pre_path = ROOT / "artifacts/pass_test/pre.json"
    out_dir = ROOT / "artifacts/egglog_rt"
    out_dir.mkdir(parents=True, exist_ok=True)
    post_path = out_dir / "post.json"

    net = json.loads(pre_path.read_text())
    next_bit = 100000
    rewritten = 0

    for mname, mod in net.get("modules", {}).items():
        cells = mod.get("cells", {})
        netnames = mod.get("netnames", {})
        # Find exclusive driving $mul cell by output SigSpec tuple
        mul_by_y: dict[tuple, tuple[str, dict]] = {}
        readers: dict[int, set[str]] = {}
        for cname, c in cells.items():
            dirs = c.get("port_directions", {})
            conns = c.get("connections", {})
            for pname, pdir in dirs.items():
                if pdir == "input":
                    for b in conns.get(pname, []):
                        if isinstance(b, int):
                            readers.setdefault(b, set()).add(cname)
            if c.get("type") == "$mul":
                mul_by_y[tuple(conns["Y"])] = (cname, c)

        used_muls: set[str] = set()
        add_names = [n for n, c in cells.items() if c.get("type") == "$add"]
        for aname in add_names:
            ac = cells[aname]
            aa = tuple(ac["connections"]["A"])
            ab = tuple(ac["connections"]["B"])
            # Match possibly sign/zero-extended $mul output prefixes
            m0 = m1 = None
            for yk, mv in mul_by_y.items():
                if mv[0] in used_muls:
                    continue
                if len(aa) >= len(yk) and aa[:len(yk)] == yk:
                    m0 = mv
                elif len(ab) >= len(yk) and ab[:len(yk)] == yk:
                    m1 = mv
            if not m0 or not m1 or m0[0] == m1[0]:
                continue
            # Fanout safety: intermediate products must only feed this $add
            if any(readers.get(b, set()) - {aname} for b in m0[1]["connections"]["Y"] if isinstance(b, int)):
                continue
            if any(readers.get(b, set()) - {aname} for b in m1[1]["connections"]["Y"] if isinstance(b, int)):
                continue

            # Canonicalize wire tokens for egglog
            def tok(bits): return "w_" + "_".join(str(b) for b in bits)
            c0a, c0b = m0[1]["connections"]["A"], m0[1]["connections"]["B"]
            c1a, c1b = m1[1]["connections"]["A"], m1[1]["connections"]["B"]
            if not egglog_should_factor(tok(c0a), tok(c0b), tok(c1a), tok(c1b)):
                continue

            # Determine shared operand & distinct operands
            if c0b == c1b:   x0, x1, sh = c0a, c1a, c0b
            elif c0a == c1a: x0, x1, sh = c0b, c1b, c0a
            elif c0b == c1a: x0, x1, sh = c0a, c1b, c0b
            elif c0a == c1b: x0, x1, sh = c0b, c1a, c0a
            else:
                continue

            is_signed = int(m0[1]["parameters"].get("A_SIGNED", 0))
            w_sum = len(x0) + 1
            sum_bits = list(range(next_bit, next_bit + w_sum))
            next_bit += w_sum
            y_bits = ac["connections"]["Y"]

            netnames[f"$egglog_sum_{rewritten}"] = {"hide_name": 1, "bits": sum_bits, "attributes": {}}
            cells[f"$egglog_padd_{rewritten}"] = {
                "hide_name": 1, "type": "$add",
                "parameters": {"A_SIGNED": is_signed, "B_SIGNED": is_signed, "A_WIDTH": len(x0), "B_WIDTH": len(x1), "Y_WIDTH": w_sum},
                "attributes": {},
                "port_directions": {"A": "input", "B": "input", "Y": "output"},
                "connections": {"A": x0, "B": x1, "Y": sum_bits},
            }
            cells[f"$egglog_fmul_{rewritten}"] = {
                "hide_name": 1, "type": "$mul",
                "parameters": {"A_SIGNED": is_signed, "B_SIGNED": is_signed, "A_WIDTH": w_sum, "B_WIDTH": len(sh), "Y_WIDTH": len(y_bits)},
                "attributes": {},
                "port_directions": {"A": "input", "B": "input", "Y": "output"},
                "connections": {"A": sum_bits, "B": sh, "Y": y_bits},
            }
            del cells[m0[0]]
            del cells[m1[0]]
            del cells[aname]
            used_muls.add(m0[0])
            used_muls.add(m1[0])
            rewritten += 1

    post_path.write_text(json.dumps(net))
    print(f"egglog RTLIL round-trip: rewrote {rewritten} pair(s) -> {post_path}")

    # Reload BOTH pre.json & post.json into Yosys 0.52 synth_xilinx and compare real stats!
    def yosys_stat(rel_json: str) -> dict:
        p = subprocess.run(
            ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:ro",
             "localhost/ebaz-openxc7:2026-11-28", "sh", "-c",
             f"yosys -Q -q -p \"read_json /work/{rel_json}; synth_xilinx -arch xc7 -top pair_mul_comb_8 -noiopad; tee -o /tmp/s.json stat -json\" && echo __J__ && cat /tmp/s.json"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=True,
        )
        c = json.loads(p.stdout.split("__J__", 1)[1].strip())["design"]["num_cells_by_type"]
        return dict(LUT=sum(v for k, v in c.items() if k.startswith("LUT")),
                    FF=sum(v for k, v in c.items() if k in {"FDRE", "FDSE", "FDCE", "FDPE"}),
                    DSP48E1=c.get("DSP48E1", 0), CARRY4=c.get("CARRY4", 0))

    b = yosys_stat("artifacts/pass_test/pre.json")
    o = yosys_stat("artifacts/egglog_rt/post.json")
    print(f"  Yosys synth_xilinx BASE (pre.json) : {b}")
    print(f"  Yosys synth_xilinx EGGLOG (post.json): {o}")
    assert o["DSP48E1"] == 4 and b["DSP48E1"] == 8, f"Expected 8->4 DSP, got {b}->{o}"
    print("PASS: FULL EGGLOG <-> YOSYS RTLIL JSON ROUND-TRIP PROVEN (8 -> 4 DSP48E1, -50%!)")


if __name__ == "__main__":
    main()
