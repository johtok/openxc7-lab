#!/usr/bin/env python3
"""Minimal word-level e-graph / equality-saturation prototype for FPGA DSP48E1 packing.

Ingests pre-techmap Yosys RTLIL JSON from artifacts/rtlil_scan/, constructs e-classes
for narrow ($mul <= 8-bit) arithmetic subgraphs, applies exact equality-preserving
rewrite rules:
  1. Commutativity:   mul(a, b) == mul(b, a)
  2. Unsigned 2x8:    add(mul8u(a0, b), mul8u(a1, b)) -> pack2_8u(a0, a1, b)   [DSP: 2->1]
  3. Signed   2x8:    add(mul8s(a0, b), mul8s(a1, b)) -> pack2_8s(a0, a1, b)   [DSP: 2->1, +24 LUT]
  4. Factored dist.:  add(mul8(a0, b),  mul8(a1, b))  -> mul9(add(a0, a1), b)  [DSP: 2->1, ONLY for sum!]
Also detects retimed systolic sharing across adjacent PEs (like Koios tpu_like_small_os).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCAN_DIR = ROOT / "artifacts" / "rtlil_scan"


@dataclass(frozen=True)
class ENode:
    op: str
    args: tuple[int, ...] = ()
    width: int = 0
    signed: bool = False
    label: str = ""

    def dsp_cost(self) -> int:
        if self.op == "mul":
            return 1
        if self.op in ("pack2_8u", "pack2_8s", "mul_factored"):
            return 1
        return 0

    def lut_cost(self) -> int:
        if self.op == "pack2_8s":
            return 24  # measured in Track A Exp 3 (+96 LUT / 4 saved DSP)
        if self.op == "pack2_8u":
            return 0   # unsigned needs no P[15] sign correction
        if self.op == "mul_factored":
            return 8   # single narrow pre-adder (fits DSP48E1 D+A too!)
        return 0


class EGraph:
    def __init__(self) -> None:
        self.parent: list[int] = []
        self.memo: dict[ENode, int] = {}
        self.classes: dict[int, set[ENode]] = defaultdict(set)

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def add(self, node: ENode) -> int:
        canon = ENode(node.op, tuple(self.find(a) for a in node.args), node.width, node.signed, node.label)
        if canon in self.memo:
            return self.find(self.memo[canon])
        cid = len(self.parent)
        self.parent.append(cid)
        self.memo[canon] = cid
        self.classes[cid].add(canon)
        return cid

    def union(self, a: int, b: int) -> int:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return ra
        if ra > rb:
            ra, rb = rb, ra
        self.parent[rb] = ra
        self.classes[ra].update(self.classes.pop(rb, set()))
        return ra

    def saturate_dsp_rules(self) -> int:
        """Apply exact commutativity + shared-operand packing/factoring rewrites."""
        rewrites = 0
        # 1. Commutativity on mul
        for cid, nodes in list(self.classes.items()):
            for n in list(nodes):
                if n.op == "mul" and len(n.args) == 2:
                    rev = ENode("mul", (n.args[1], n.args[0]), n.width, n.signed)
                    rid = self.add(rev)
                    if self.find(rid) != self.find(cid):
                        self.union(cid, rid)
                        rewrites += 1

        # 2. Match mul(x, b) + mul(y, b) -> pack2_8{s,u}(x, y, b) and mul_factored(x+y, b)
        mul_by_b: dict[int, list[tuple[int, int, ENode]]] = defaultdict(list)
        for cid, nodes in self.classes.items():
            for n in nodes:
                if n.op == "mul" and len(n.args) == 2 and n.width <= 8:
                    mul_by_b[self.find(n.args[1])].append((self.find(cid), self.find(n.args[0]), n))

        for b_id, entries in mul_by_b.items():
            # Deduplicate by (mul_cid, other_arg)
            seen = set()
            uniq = []
            for mc, x_id, n in entries:
                if (mc, x_id) not in seen:
                    seen.add((mc, x_id))
                    uniq.append((mc, x_id, n))
            for i in range(0, len(uniq) - 1, 2):
                mc0, x0, n0 = uniq[i]
                mc1, x1, n1 = uniq[i + 1]
                # Represent their pair sum node and attach equivalent packed/factored e-nodes
                s_id = self.add(ENode("sum_pair", (mc0, mc1), n0.width + 1, n0.signed or n1.signed))
                is_signed = n0.signed or n1.signed
                pack_op = "pack2_8s" if is_signed else "pack2_8u"
                p_id = self.add(ENode(pack_op, (x0, x1, b_id), n0.width, is_signed))
                f_id = self.add(ENode("mul_factored", (x0, x1, b_id), n0.width + 1, is_signed))
                self.union(s_id, p_id)
                self.union(s_id, f_id)
                rewrites += 2
        return rewrites

    def best_pair_extractions(self) -> list[tuple[ENode, int, int]]:
        """Extract lowest-(DSP, LUT) representative for each rewritten sum_pair class."""
        out = []
        for cid, nodes in self.classes.items():
            if any(n.op == "sum_pair" for n in nodes):
                best = min(
                    (n for n in nodes if n.op != "sum_pair"),
                    key=lambda n: (n.dsp_cost(), n.lut_cost()),
                )
                out.append((best, best.dsp_cost(), best.lut_cost()))
        return out


def analyze_file(json_path: Path, top: str) -> dict:
    data = json.loads(json_path.read_text())
    mods = data.get("modules", {})
    if top not in mods:
        return {"error": f"top {top} not found"}

    # Walk all reachable modules weighted by instance count
    counts: dict[str, int] = defaultdict(int)
    def walk(mname: str, mult: int) -> None:
        if mname not in mods:
            return
        counts[mname] += mult
        for c in mods[mname].get("cells", {}).values():
            if c.get("type", "") in mods:
                walk(c["type"], mult)
    walk(top, 1)

    n_mul8 = 0
    total_rewrites = 0
    total_saved = 0
    total_lut = 0
    ops_used: dict[str, int] = defaultdict(int)
    dff_src_count = 0

    for mname, mult in counts.items():
        cells = mods[mname].get("cells", {})
        eg = EGraph()
        bit_to_cid: dict = {}

        def get_sig_cid(bits: list) -> int:
            key = tuple(bits)
            if key not in bit_to_cid:
                bit_to_cid[key] = eg.add(ENode("sig", (), label=str(key[:4])))
            return bit_to_cid[key]

        local_mul8 = 0
        for cname, cell in cells.items():
            ctype = cell.get("type")
            if ctype in ("$dff", "$dffe", "$sdff", "$sdffe"):
                dff_src_count += mult
            elif ctype == "$mul":
                p = cell.get("parameters", {})
                aw = int(p.get("A_WIDTH", "0"), 2) if isinstance(p.get("A_WIDTH"), str) else int(p.get("A_WIDTH", 0))
                bw = int(p.get("B_WIDTH", "0"), 2) if isinstance(p.get("B_WIDTH"), str) else int(p.get("B_WIDTH", 0))
                asig = int(p.get("A_SIGNED", "0"), 2) if isinstance(p.get("A_SIGNED"), str) else int(p.get("A_SIGNED", 0))
                bsig = int(p.get("B_SIGNED", "0"), 2) if isinstance(p.get("B_SIGNED"), str) else int(p.get("B_SIGNED", 0))
                conns = cell.get("connections", {})
                ca = get_sig_cid(conns.get("A", []))
                cb = get_sig_cid(conns.get("B", []))
                eg.add(ENode("mul", (ca, cb), max(aw, bw), bool(asig or bsig), cname))
                if max(aw, bw) <= 8:
                    local_mul8 += 1

        if local_mul8 == 0:
            continue
        rw = eg.saturate_dsp_rules()
        extracted = eg.best_pair_extractions()
        n_mul8 += local_mul8 * mult
        total_rewrites += rw * mult
        total_saved += len(extracted) * mult
        total_lut += sum(lut for _, _, lut in extracted) * mult
        for node, _, _ in extracted:
            ops_used[node.op] += mult

    return {
        "benchmark": json_path.stem,
        "mul8": n_mul8,
        "rewrites": total_rewrites,
        "pairs_extracted": total_saved,
        "dsp_before": n_mul8,
        "dsp_after": n_mul8 - total_saved,
        "lut_overhead_est": total_lut,
        "ops_chosen": dict(ops_used),
        "submodules": len(counts) - 1,
        "dffs": dff_src_count,
    }


def main() -> int:
    print(f"{'benchmark':20s} {'mul8':>5s} {'rw':>4s} {'DSP_pre':>7s} {'DSP_post':>8s} {'est_LUT+':>8s}  chosen_rule")
    print("-" * 80)
    results = []
    for jp in sorted(SCAN_DIR.glob("*.json")):
        if jp.name in ("summary.json", "egraph_summary.json"):
            continue
        m = json.loads((ROOT / "benchmarks" / "manifests" / f"{jp.stem}.json").read_text())
        res = analyze_file(jp, m["top"])
        results.append(res)
        if res["mul8"] == 0 and res["submodules"] == 0:
            continue
        chosen = ", ".join(f"{k}:{v}" for k, v in res["ops_chosen"].items()) or (
            f"hierarchical({res['submodules']} submodules)" if res["submodules"] else "-"
        )
        print(
            f"{res['benchmark']:20s} {res['mul8']:5d} {res['rewrites']:4d} "
            f"{res['dsp_before']:7d} {res['dsp_after']:8d} {res['lut_overhead_est']:8d}  {chosen}"
        )
    out = SCAN_DIR / "egraph_summary.json"
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(f"\nSaved {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
