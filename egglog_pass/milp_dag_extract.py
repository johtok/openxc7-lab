#!/usr/bin/env python3
"""
True DAG-Aware MILP Extractor for OpenXC7 Lab (using open-source HiGHS via scipy.optimize.milp).
Inspired by SkyEgg (arXiv:2511.15323) and extraction-gym:
Unlike greedy tree extraction (which double-counts shared subexpressions like `sum_x`
across packed DSP48E1 groups), this formulates exact whole-design extraction as a
Mixed-Integer Linear Program enforcing:
  - Exactly one implementation chosen per layer
  - Shared `sum_x` register charged ONCE per layer if ANY group uses offset-binary packing
  - Hard XC7Z010 device resource constraints (DSP48E1 <= 80, CARRY4 <= budget)
"""
from dataclasses import dataclass
import numpy as np
from scipy.optimize import milp, LinearConstraint, Bounds


@dataclass(frozen=True)
class LayerOption:
    layer: str
    impl: str
    dsps: int
    carry4: int
    lut: int
    uses_sum_x: bool = False


def solve_whole_chip(layers: dict[str, list[LayerOption]], dsp_budget: int = 80, carry4_budget: int = 1200):
    """Find globally minimum-LUT (tie-break DSP) DAG assignment under hard device budgets."""
    all_opts: list[LayerOption] = []
    layer_names = list(layers.keys())
    for ln in layer_names:
        all_opts.extend(layers[ln])

    n_opts = len(all_opts)
    n_layers = len(layer_names)
    # Variables: [x_0 .. x_{n_opts-1}, s_0 .. s_{n_layers-1}]
    #   x_i in {0,1}: select option i
    #   s_l in {0,1}: shared `sum_x` register instantiated for layer l (charged ONCE!)
    n_vars = n_opts + n_layers

    # Objective: minimize weighted (LUT + 2*CARRY4 + 8*DSP) — reflects XC7Z010 area pressure
    c = np.zeros(n_vars)
    for i, op in enumerate(all_opts):
        c[i] = op.lut + 2.0 * op.carry4 + 8.0 * op.dsps
    for l in range(n_layers):
        c[n_opts + l] = 32.0 + 2.0 * 3.0  # shared 10-bit sum_x register (paid ONCE per layer!)

    A_rows, lb_list, ub_list = [], [], []

    # 1. Exactly one option per layer
    offset = 0
    for l, ln in enumerate(layer_names):
        k = len(layers[ln])
        row = np.zeros(n_vars)
        row[offset:offset + k] = 1.0
        A_rows.append(row); lb_list.append(1.0); ub_list.append(1.0)
        # 2. Sharing constraint: if ANY option using sum_x is chosen in layer l, s_l >= x_i
        for j, op in enumerate(layers[ln]):
            if op.uses_sum_x:
                srow = np.zeros(n_vars)
                srow[offset + j] = 1.0
                srow[n_opts + l] = -1.0
                A_rows.append(srow); lb_list.append(-np.inf); ub_list.append(0.0)
        offset += k

    # 3. Hard DSP48E1 budget: sum(dsps_i * x_i) <= dsp_budget
    drow = np.zeros(n_vars)
    for i, op in enumerate(all_opts):
        drow[i] = op.dsps
    A_rows.append(drow); lb_list.append(-np.inf); ub_list.append(float(dsp_budget))

    # 4. Hard CARRY4 budget: sum(carry4_i * x_i) + 3 * sum(s_l) <= carry4_budget
    crow = np.zeros(n_vars)
    for i, op in enumerate(all_opts):
        crow[i] = op.carry4
    for l in range(n_layers):
        crow[n_opts + l] = 3.0
    A_rows.append(crow); lb_list.append(-np.inf); ub_list.append(float(carry4_budget))

    res = milp(
        c=c,
        integrality=np.ones(n_vars),
        bounds=Bounds(np.zeros(n_vars), np.ones(n_vars)),
        constraints=LinearConstraint(np.array(A_rows), lb_list, ub_list),
    )
    if not res.success:
        return None
    x = np.round(res.x).astype(int)
    chosen = [all_opts[i] for i in range(n_opts) if x[i] == 1]
    shared_sx = [layer_names[l] for l in range(n_layers) if x[n_opts + l] == 1]
    tot_dsp = sum(o.dsps for o in chosen)
    tot_c4 = sum(o.carry4 for o in chosen) + 3 * len(shared_sx)
    tot_lut = sum(o.lut for o in chosen) + 32 * len(shared_sx)
    return {"chosen": chosen, "shared_sx": shared_sx, "dsp": tot_dsp, "carry4": tot_c4, "lut": tot_lut, "obj": round(float(res.fun), 1)}


def main():
    print("=== HiGHS MILP Whole-Chip DAG E-Graph Extractor (XC7Z010: 80 DSP48E1) ===")

    # Scenario A: Our real deployed qnn_digits.onnx (64->15->10, UINT2 x INT2)
    qnn_small = {
        "L1_64x15": [
            LayerOption("L1_64x15", "fabric_lut",        0,  70, 820, False),
            LayerOption("L1_64x15", "baseline_dsp",     15,   0, 120, False),
            LayerOption("L1_64x15", "pack3_offset_bcast", 5, 15, 220, True),
        ],
        "L2_15x10": [
            LayerOption("L2_15x10", "fabric_lut",        0,  43, 530, False),
            LayerOption("L2_15x10", "baseline_dsp",     10,   0,  80, False),
            LayerOption("L2_15x10", "pack3_offset_bcast", 4,  9, 150, True),
        ],
    }

    # Scenario B: Ambitious 3-layer quantized network (210 MACs/cycle — IMPOSSIBLE unpacked on XC7Z010!)
    qnn_big = {
        "L1_conv_u4_64": [
            LayerOption("L1_conv_u4_64", "baseline_dsp",     64,   0,  512, False),
            LayerOption("L1_conv_u4_64", "pack2_u4xs4",      32, 160, 1376, False),
        ],
        "L2_fc_u2_96": [
            LayerOption("L2_fc_u2_96",   "fabric_lut",        0, 288, 3072, False),
            LayerOption("L2_fc_u2_96",   "baseline_dsp",     96,   0,  768, False),
            LayerOption("L2_fc_u2_96",   "pack3_offset_bcast", 32, 96, 1120, True),
        ],
        "L3_fc_tern_48": [
            LayerOption("L3_fc_tern_48", "baseline_dsp",     48,   0,  384, False),
            LayerOption("L3_fc_tern_48", "pack3_u4xtern",    16,  96,  544, False),
        ],
    }

    for title, net, c4_cap in [
        ("Scenario A: qnn_digits.onnx (25 MACs, XC7Z010)", qnn_small, 200),
        ("Scenario B: 3-Layer 208-MAC QNN (OVER 80 DSP unpacked!)", qnn_big, 600),
    ]:
        print(f"\n{title}  [DSP <= 80, CARRY4 <= {c4_cap}]")
        sol = solve_whole_chip(net, dsp_budget=80, carry4_budget=c4_cap)
        assert sol is not None, "Expected feasible MILP solution!"
        for op in sol["chosen"]:
            sx_tag = " (+shared sum_x)" if op.uses_sum_x else ""
            print(f"  {op.layer:14s} -> {op.impl:20s} DSP={op.dsps:2d} C4={op.carry4:3d} LUT={op.lut:4d}{sx_tag}")
        print(f"  TOTAL: DSP={sol['dsp']}/80  CARRY4={sol['carry4']}  LUT={sol['lut']}  shared_sum_x_layers={sol['shared_sx']}")


if __name__ == "__main__":
    main()
