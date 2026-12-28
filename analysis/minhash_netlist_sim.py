#!/usr/bin/env python3
"""
MinHash / Weighted Jaccard Netlist Similarity on real `artifacts/shells/*/top.json`.
Finds each shell's closest structural twin so new designs can reuse tuned recipes!
"""
from __future__ import annotations
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def cell_bag(path: Path) -> Counter[str]:
    data = json.loads(path.read_text())
    bag: Counter[str] = Counter()
    for mod in data.get("modules", {}).values():
        for c in mod.get("cells", {}).values():
            bag[c.get("type", "?")] += 1
    return bag


def weighted_jaccard(a: Counter[str], b: Counter[str]) -> float:
    keys = set(a) | set(b)
    inter = sum(min(a[k], b[k]) for k in keys)
    union = sum(max(a[k], b[k]) for k in keys)
    return inter / union if union else 0.0


def main() -> None:
    targets = ["ebaz_gpio_u1_400mac", "ebaz_gpio_u1_400mac_mreg1", "ebaz_gpio_u2_240mac",
               "ebaz_gpio_qnn_4x", "ebaz_gpio_qnn_10x", "ebaz_gpio_kws", "ebaz_gpio_bnn12k"]
    bags = {n: cell_bag(ROOT / "artifacts/shells" / n / "top.json") for n in targets if (ROOT / "artifacts/shells" / n / "top.json").exists()}
    print("=== Weighted Jaccard Netlist Similarity (Real top.json Cell Bags) ===")
    for n, b in bags.items():
        best_m, best_s = max(((m, weighted_jaccard(b, mb)) for m, mb in bags.items() if m != n), key=lambda x: x[1])
        print(f"  {n:26s} -> closest: {best_m:26s}  (Jaccard={best_s:.3f})")


if __name__ == "__main__":
    main()
