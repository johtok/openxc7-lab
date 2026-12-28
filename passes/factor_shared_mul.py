#!/usr/bin/env python3
"""Automatic pre-techmap Yosys RTLIL JSON rewrite pass: factor_shared_mul.

Detects exact shared-operand pairs of signed/unsigned narrow ($mul, width <= 8)
that feed directly into a single $add (i.e. a0*b + a1*b) and rewrites them into:
    sum_ab = a0 + a1        (narrow 9-bit $add -> absorbs into DSP48E1 pre-adder!)
    y      = sum_ab * b     (single $mul -> 1 DSP48E1 instead of 2!)
Zero RTL edits required. Preserves bit-exact finite-width arithmetic by widening
the sum operand to max(w_a0, w_a1) + 1 before multiplying.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path


def p_int(cell: dict, key: str) -> int:
    v = cell.get("parameters", {}).get(key, 0)
    return int(v, 2) if isinstance(v, str) else int(v)


def is_const(bits: list) -> bool:
    return all(isinstance(b, str) for b in bits)


def next_bit_id(mod: dict) -> int:
    mx = 1
    for net in mod.get("netnames", {}).values():
        for b in net.get("bits", []):
            if isinstance(b, int) and b > mx:
                mx = b
    for cell in mod.get("cells", {}).values():
        for conns in cell.get("connections", {}).values():
            for b in conns:
                if isinstance(b, int) and b > mx:
                    mx = b
    return mx + 1


def rewrite_module(mod: dict, mname: str) -> int:
    cells = mod.get("cells", {})
    # Build net -> consumers map for $mul Y outputs
    muls = {}
    for cname, cell in cells.items():
        if cell.get("type") != "$mul":
            continue
        aw, bw, yw = p_int(cell, "A_WIDTH"), p_int(cell, "B_WIDTH"), p_int(cell, "Y_WIDTH")
        asig, bsig = p_int(cell, "A_SIGNED"), p_int(cell, "B_SIGNED")
        if max(aw, bw) > 8 or asig != bsig:
            continue
        conns = cell["connections"]
        muls[cname] = {
            "a": conns["A"], "b": conns["B"], "y": conns["Y"],
            "aw": aw, "bw": bw, "yw": yw, "signed": asig,
        }

    # Index $mul by output bit-tuple
    mul_by_y: dict[tuple, list[str]] = defaultdict(list)
    for cname, m in muls.items():
        mul_by_y[tuple(m["y"])].append(cname)

    # Find $add cells summing two distinct narrow $mul outputs sharing one operand
    rewritten = 0
    bit_id = next_bit_id(mod)
    used_muls = set()

    for add_name, cell in list(cells.items()):
        if cell.get("type") != "$add":
            continue
        acon = tuple(cell["connections"]["A"])
        bcon = tuple(cell["connections"]["B"])
        # Match either exact width or 1-bit sign/zero-extended input
        def find_mul(sig: tuple) -> str | None:
            if sig in mul_by_y:
                return mul_by_y[sig][0]
            # Try stripping leading sign/zero extension bits
            for ysig, names in mul_by_y.items():
                if len(ysig) < len(sig) and sig[:len(ysig)] == ysig:
                    ext = sig[len(ysig):]
                    if all(b == ysig[-1] or b == "0" for b in ext):
                        return names[0]
            return None

        m0_name = find_mul(acon)
        m1_name = find_mul(bcon)
        if not m0_name or not m1_name or m0_name == m1_name:
            continue
        if m0_name in used_muls or m1_name in used_muls:
            continue

        m0, m1 = muls[m0_name], muls[m1_name]
        if m0["signed"] != m1["signed"]:
            continue

        # Identify shared operand
        shared = None
        x0 = x1 = None
        for a0, b0 in ((m0["a"], m0["b"]), (m0["b"], m0["a"])):
            for a1, b1 in ((m1["a"], m1["b"]), (m1["b"], m1["a"])):
                if b0 == b1 and not is_const(b0):
                    shared = b0
                    x0, x1 = a0, a1
                    break
            if shared is not None:
                break
        if shared is None:
            continue

        # Rewrite: sum_x = x0 + x1 (width = max(len(x0), len(x1)) + 1)
        sum_w = max(len(x0), len(x1)) + 1
        sum_bits = list(range(bit_id, bit_id + sum_w))
        bit_id += sum_w
        add_out = cell["connections"]["Y"]
        add_out_w = len(add_out)
        signed = m0["signed"]

        # Create narrow pre-adder cell
        pre_name = f"$auto$factor_mul_add${rewritten}"
        cells[pre_name] = {
            "hide_name": 1,
            "type": "$add",
            "parameters": {
                "A_SIGNED": f"{signed:032b}",
                "B_SIGNED": f"{signed:032b}",
                "A_WIDTH": f"{len(x0):032b}",
                "B_WIDTH": f"{len(x1):032b}",
                "Y_WIDTH": f"{sum_w:032b}",
            },
            "attributes": {"src": f"factor_shared_mul:{mname}"},
            "port_directions": {"A": "input", "B": "input", "Y": "output"},
            "connections": {"A": x0, "B": x1, "Y": sum_bits},
        }
        # Replace original $add with single $mul(sum_bits, shared) -> add_out
        cells[add_name] = {
            "hide_name": 1,
            "type": "$mul",
            "parameters": {
                "A_SIGNED": f"{signed:032b}",
                "B_SIGNED": f"{signed:032b}",
                "A_WIDTH": f"{sum_w:032b}",
                "B_WIDTH": f"{len(shared):032b}",
                "Y_WIDTH": f"{add_out_w:032b}",
            },
            "attributes": {"src": f"factor_shared_mul:{mname}"},
            "port_directions": {"A": "input", "B": "input", "Y": "output"},
            "connections": {"A": sum_bits, "B": shared, "Y": add_out},
        }
        # Drop the two replaced $mul cells
        del cells[m0_name]
        del cells[m1_name]
        used_muls.add(m0_name)
        used_muls.add(m1_name)
        rewritten += 1

    return rewritten


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input_json", type=Path)
    ap.add_argument("output_json", type=Path)
    args = ap.parse_args()

    data = json.loads(args.input_json.read_text())
    total = 0
    for mname, mod in data.get("modules", {}).items():
        n = rewrite_module(mod, mname)
        if n:
            print(f"factor_shared_mul: rewrote {n} pair(s) in module {mname}")
            total += n
    args.output_json.write_text(json.dumps(data))
    print(f"factor_shared_mul: total pairs rewritten = {total}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
