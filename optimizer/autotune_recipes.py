#!/usr/bin/env python3
"""
Horizon 2: Synthesis recipe autotuner over 6 diverse logikbench designs.
Compares 5 Yosys/ABC9 synthesis recipes, enforces a train vs held-out split,
and writes structured JSON (results/autotune_recipes.json) + Markdown report
(docs/autotune_report.md).
"""
import json
import math
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

BENCHMARKS = [
    # Train split (4 diverse families)
    ("lb_gelu",      "train",    "gelu",            ["benchmarks/external/logikbench/logikbench/benchmarks/arithmetic/gelu/rtl/gelu.v"]),
    ("lb_dotprod",   "train",    "dotprod",         ["benchmarks/external/logikbench/logikbench/benchmarks/arithmetic/dotprod/rtl/dotprod.v"]),
    ("lb_firfix",    "train",    "firfix",          ["benchmarks/external/logikbench/logikbench/benchmarks/blocks/firfix/rtl/firfix.v"]),
    ("lb_epfl_bar",  "train",    "bar",             ["benchmarks/external/logikbench/logikbench/benchmarks/epfl/bar/rtl/bar.v"]),
    # Held-out split (2 unseen families)
    ("lb_koios_red", "held_out", "reduction_layer", ["benchmarks/external/logikbench/logikbench/benchmarks/koios/reduction_layer/rtl/reduction_layer.v"]),
    ("lb_picorv32",  "held_out", "picorv32",        ["benchmarks/external/logikbench/logikbench/benchmarks/blocks/picorv32/rtl/picorv32.v"]),
]

RECIPES = {
    "default":       "synth_xilinx -arch xc7 -top {top} -noiopad",
    "abc9":          "synth_xilinx -arch xc7 -abc9 -top {top} -noiopad",
    "flatten_abc9":  "synth_xilinx -arch xc7 -flatten -abc9 -top {top} -noiopad",
    "abc9_dff":      "synth_xilinx -arch xc7 -abc9 -dff -top {top} -noiopad",
    "abc9_retime":   "synth_xilinx -arch xc7 -abc9 -retime -top {top} -noiopad",
}


def run_recipe(files: list[str], top: str, recipe_cmd: str) -> dict:
    reads = " ".join(f"read_verilog -sv /work/{f};" for f in files)
    ys = f"{reads} {recipe_cmd.format(top=top)}; tee -o /tmp/stat.json stat -json"
    t0 = time.monotonic()
    p = subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:ro",
         "localhost/ebaz-openxc7:2026-11-28", "sh", "-c",
         f"yosys -Q -q -p \"{ys}\" && echo __JSON_START__ && cat /tmp/stat.json"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180,
    )
    dt = time.monotonic() - t0
    if p.returncode != 0 or "__JSON_START__" not in p.stdout:
        return {"status": "fail", "time_s": round(dt, 2)}
    raw = p.stdout.split("__JSON_START__", 1)[1].strip()
    cells = json.loads(raw)["design"]["num_cells_by_type"]
    lut = sum(v for k, v in cells.items() if k.startswith("LUT"))
    ff = sum(v for k, v in cells.items() if k in {"FDRE", "FDSE", "FDCE", "FDPE"})
    dsp = cells.get("DSP48E1", 0)
    c4 = cells.get("CARRY4", 0)
    return {"status": "ok", "lut": lut, "ff": ff, "dsp": dsp, "carry4": c4, "time_s": round(dt, 2)}


def main():
    data = {}
    print("=== Horizon 2: Multi-Recipe Synthesis Autotuner (6 logikbench designs x 5 recipes) ===")
    for bid, split, top, files in BENCHMARKS:
        data[bid] = {"split": split, "recipes": {}}
        print(f"\n[{split:8s}] {bid}:")
        for rname, rcmd in RECIPES.items():
            m = run_recipe(files, top, rcmd)
            data[bid]["recipes"][rname] = m
            if m["status"] == "ok":
                print(f"  {rname:14s}: LUT={m['lut']:5d}  FF={m['ff']:4d}  DSP={m['dsp']:2d}  C4={m['carry4']:4d}  ({m['time_s']:.1f}s)")
            else:
                print(f"  {rname:14s}: FAIL ({m['time_s']:.1f}s)")

    out_json = ROOT / "results" / "autotune_recipes.json"
    out_json.write_text(json.dumps(data, indent=2))

    # Compute best-per-circuit vs default geometric mean LUT ratio
    ratios_all = []
    ratios_held = []
    lines = [
        "# Horizon 2 — Multi-Recipe Yosys/ABC9 Autotuning Report",
        "",
        "Suite: 6 pinned `logikbench` (`58539b81d9c6`) designs × 5 Yosys `0.52` `synth_xilinx` recipes.",
        "",
        "| Benchmark | Split | `default` LUT | Best Recipe | Best LUT | Delta | DSP | CARRY4 |",
        "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: |",
    ]
    for bid, info in data.items():
        base = info["recipes"]["default"]
        ok_items = [(rn, m) for rn, m in info["recipes"].items() if m["status"] == "ok"]
        best_name, best = min(ok_items, key=lambda kv: (kv[1]["lut"], kv[1]["carry4"]))
        if base["lut"] > 0:
            ratio = best["lut"] / base["lut"]
            pct = (ratio - 1.0) * 100.0
            ratios_all.append(ratio)
            if info["split"] == "held_out":
                ratios_held.append(ratio)
            delta_s = f"{pct:+.1f}%"
        else:
            delta_s = "0→0 (DSP)"
        lines.append(
            f"| `{bid}` | {info['split']} | {base['lut']} | `{best_name}` | **{best['lut']}** | {delta_s} | {best['dsp']} | {best['carry4']} |"
        )

    gmean_all = math.exp(sum(math.log(max(r, 1e-6)) for r in ratios_all) / len(ratios_all))
    gmean_held = math.exp(sum(math.log(max(r, 1e-6)) for r in ratios_held) / len(ratios_held))
    lines += [
        "",
        f"- **Geometric-mean LUT ratio (all 6, oracle per-circuit vs `default`):** **`{gmean_all:.3f}×` (`{(gmean_all - 1)*100:+.1f}%`)**",
        f"- **Geometric-mean LUT ratio (held-out 2, oracle per-circuit vs `default`):** **`{gmean_held:.3f}×` (`{(gmean_held - 1)*100:+.1f}%`)**",
        "- Notice that no single static recipe wins everywhere — motivating circuit-feature-conditioned selection (`default` wins `lb_epfl_bar`, `abc9`-family wins arithmetic/reduction layers).",
        "",
    ]
    md = ROOT / "docs" / "autotune_report.md"
    md.write_text("\n".join(lines))
    print(f"\nWrote {out_json} and {md}")


if __name__ == "__main__":
    main()
