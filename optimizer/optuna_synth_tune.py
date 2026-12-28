#!/usr/bin/env python3
"""
Real multi-objective Optuna (NSGA-II / TPE) synthesis recipe optimizer for Yosys 0.52!
Searches a rich legal Yosys/ABC9 + pass-ordering space over TWO contrasting
logikbench workloads:
  1. lb_koios_red (10,351 LUT default; real Koios ML reduction layer)
  2. lb_epfl_bar  (512 LUT default; EPFL barrel shifter where plain -abc9 REGRESSED +12.1%!)

Objectives (minimized jointly — true Pareto frontier, zero arbitrary scalarization):
  (1) LUT count
  (2) CARRY4 count
  (3) synthesis wall-clock seconds
"""
import json
import subprocess
import time
from pathlib import Path
import optuna

optuna.logging.set_verbosity(optuna.logging.WARNING)

ROOT = Path(__file__).resolve().parents[1]

WORKLOADS = [
    {
        "id": "lb_koios_red",
        "top": "reduction_layer",
        "files": ["benchmarks/external/logikbench/logikbench/benchmarks/koios/reduction_layer/rtl/reduction_layer.v"],
        "n_trials": 20,
    },
    {
        "id": "lb_epfl_bar",
        "top": "bar",
        "files": ["benchmarks/external/logikbench/logikbench/benchmarks/epfl/bar/rtl/bar.v"],
        "n_trials": 20,
    },
]


def eval_recipe(files: list[str], top: str, pre_opt: str, use_abc9: bool, use_flatten: bool,
                use_dff: bool, use_nodsp: bool, use_nomux: bool, use_nowidelut: bool,
                opt_passes: int) -> tuple[int, int, float]:
    reads = " ".join(f"read_verilog -sv /work/{f};" for f in files)
    pre_cmds = {
        "none": "",
        "opt_fast": "proc; opt -fast;",
        "opt_full": "proc; opt -full;",
        "share": "proc; opt -fast; share -aggressive;",
    }[pre_opt]
    extra_opt = " ".join(["opt_clean;"] * opt_passes)
    flags = "-arch xc7"
    if use_abc9: flags += " -abc9"
    if use_flatten: flags += " -flatten"
    if use_dff: flags += " -dff"
    if use_nodsp: flags += " -nodsp"
    if use_nomux: flags += " -nomux"
    if use_nowidelut: flags += " -nowidelut"

    ys = f"{reads} {pre_cmds} {extra_opt} synth_xilinx {flags} -top {top} -noiopad; tee -o /tmp/stat.json stat -json"
    t0 = time.monotonic()
    p = subprocess.run(
        ["podman", "run", "--rm", "--pull=never", "--network=none", "-v", f"{ROOT}:/work:ro",
         "localhost/ebaz-openxc7:2026-11-28", "sh", "-c",
         f"yosys -Q -q -p \"{ys}\" && echo __J__ && cat /tmp/stat.json"],
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180,
    )
    dt = time.monotonic() - t0
    if p.returncode != 0 or "__J__" not in p.stdout:
        return 999999, 999999, dt
    raw = p.stdout.split("__J__", 1)[1].strip()
    cells = json.loads(raw)["design"]["num_cells_by_type"]
    lut = sum(v for k, v in cells.items() if k.startswith("LUT"))
    c4 = cells.get("CARRY4", 0)
    return int(lut), int(c4), round(dt, 2)


def main():
    summary = {}
    for wl in WORKLOADS:
        wid = wl["id"]
        print(f"\n=== Optuna Multi-Objective Study: {wid} ({wl['n_trials']} trials) ===")
        base_lut, base_c4, base_t = eval_recipe(wl["files"], wl["top"], "none", False, False, False, False, False, False, 0)
        print(f"  BASELINE (default): LUT={base_lut}  CARRY4={base_c4}  time={base_t:.2f}s")

        sampler = optuna.samplers.TPESampler(seed=42, multivariate=True)
        study = optuna.create_study(directions=["minimize", "minimize", "minimize"], sampler=sampler)

        def objective(trial: optuna.Trial):
            pre_opt = trial.suggest_categorical("pre_opt", ["none", "opt_fast", "opt_full", "share"])
            use_abc9 = trial.suggest_categorical("abc9", [False, True])
            use_flatten = trial.suggest_categorical("flatten", [False, True])
            use_dff = trial.suggest_categorical("dff", [False, True])
            use_nodsp = trial.suggest_categorical("nodsp", [False])  # keep DSPs legal
            use_nomux = trial.suggest_categorical("nomux", [False, True])
            use_nowidelut = trial.suggest_categorical("nowidelut", [False, True])
            opt_passes = trial.suggest_int("opt_clean_iters", 0, 2)
            lut, c4, dt = eval_recipe(wl["files"], wl["top"], pre_opt, use_abc9, use_flatten,
                                      use_dff, use_nodsp, use_nomux, use_nowidelut, opt_passes)
            return lut, c4, dt

        study.optimize(objective, n_trials=wl["n_trials"])
        pareto = sorted(study.best_trials, key=lambda t: (t.values[0], t.values[1], t.values[2]))
        print(f"  PARETO FRONT ({len(pareto)} non-dominated configs):")
        best_lut_trial = pareto[0]
        for tr in pareto[:6]:
            v = tr.values
            delta = (v[0] / base_lut - 1.0) * 100.0 if base_lut else 0.0
            print(f"    trial #{tr.number:2d}: LUT={int(v[0]):5d} ({delta:+5.1f}%)  C4={int(v[1]):4d}  t={v[2]:4.1f}s  params={tr.params}")

        summary[wid] = {
            "baseline": {"lut": base_lut, "carry4": base_c4, "time_s": base_t},
            "best_lut": {"lut": int(best_lut_trial.values[0]), "carry4": int(best_lut_trial.values[1]),
                         "time_s": best_lut_trial.values[2], "params": best_lut_trial.params},
            "pareto_count": len(pareto),
        }

    out_json = ROOT / "results" / "optuna_synth_tune.json"
    out_json.write_text(json.dumps(summary, indent=2))
    print(f"\nSaved -> {out_json}")


if __name__ == "__main__":
    main()
