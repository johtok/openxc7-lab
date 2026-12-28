#!/usr/bin/env python3
"""
Horizon 2: E-graph-style Pareto-front arithmetic optimizer for XC7Z010 (80 DSP48E1).
Given a layer's (mac_count, w_a, w_b, b_signed, acc_window, fanout_safe, reduced_sum),
saturates all legally proven equivalent implementations and extracts the exact
Pareto-optimal frontier under (DSP_budget, CARRY4_budget).
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class Impl:
    name: str
    dsps: int
    carry4: int
    est_lut: int
    proven_ref: str


def saturate_layer(name: str, macs: int, w_a: int, w_b: int, b_signed: bool,
                   acc_window: int, is_ternary: bool = False, reduced_sum: bool = False) -> list[Impl]:
    """Generate all Z3-proven equivalent DSP48E1 implementations for one layer."""
    impls: list[Impl] = []
    # 1. Baseline: 1 DSP48E1 per MAC (or fabric LUT if <=4b unsigned default synth_xilinx)
    if b_signed:
        impls.append(Impl("baseline_dsp", macs, 0, macs * 8, "synth_xilinx default"))
    else:
        impls.append(Impl("baseline_lut", 0, macs * (5 if w_a == 4 else 3), macs * (78 if w_a == 4 else 32), "synth_xilinx default"))

    # 2. Shared-operand pre-adder factoring (when pairs are summed)
    if reduced_sum and macs % 2 == 0 and w_a <= 8 and w_b <= 8:
        impls.append(Impl("factor_shared_mul", macs // 2, (macs // 2) * 3, (macs // 2) * 14, "smt_verify_passes.py"))

    # 3. 2-lane UINT4 x UINT4 (k=17, T<=582, zero-corr)
    if not b_signed and w_a <= 4 and w_b <= 4 and acc_window <= 582 and macs % 2 == 0:
        impls.append(Impl("pack2_u4xu4_pacc", macs // 2, 0, (macs // 2) * 8, "smt_verify_passes.py (UNSAT)"))

    # 4. 3-lane UINT2 x UINT2 (k=10, T<=113, zero-corr)
    if not b_signed and w_a <= 2 and w_b <= 2 and acc_window <= 113 and macs % 3 == 0:
        impls.append(Impl("pack3_u2xu2_pacc", macs // 3, 0, (macs // 3) * 15, "smt_verify_passes.py (UNSAT)"))

    # 5. 3-lane UINT3 x UINT3 (k=10, T<=20, zero-corr)
    if not b_signed and w_a <= 3 and w_b <= 3 and acc_window <= 20 and macs % 3 == 0:
        impls.append(Impl("pack3_u3xu3_pacc", macs // 3, 0, (macs // 3) * 15, "smt_verify_unified_pack.py (UNSAT)"))

    # 6. 2-lane ReLU UINT4 x INT4 (k=17, T<=546, 1-bit borrow-corr)
    if b_signed and w_a <= 4 and w_b <= 4 and acc_window <= 546 and macs % 2 == 0:
        c4 = (macs // 2) * (1 if reduced_sum else 5)
        lut = (macs // 2) * (16 if reduced_sum else 43)
        rule = "smt_verify_horizon1.py (fused)" if reduced_sum else "smt_verify_unified_pack.py (UNSAT)"
        impls.append(Impl("pack2_u4xs4_pacc", macs // 2, c4, lut, rule))

    # 7. 3-lane ReLU UINT2 x INT2 (k=10, T<=85, cascading borrow-corr)
    if b_signed and w_a <= 2 and w_b <= 2 and acc_window <= 85 and macs % 3 == 0:
        impls.append(Impl("pack3_u2xs2_pacc", macs // 3, (macs // 3) * 6, (macs // 3) * 32, "smt_verify_unified_pack.py (UNSAT)"))

    # 8. 3-lane Ternary UINT4 x {-1,0,+1} (k=10, T<=34, A[24]==0)
    if is_ternary and b_signed and w_a <= 4 and w_b == 2 and acc_window <= 34 and macs % 3 == 0:
        impls.append(Impl("pack3_u4xtern_pacc", macs // 3, (macs // 3) * 6, (macs // 3) * 34, "smt_verify_horizon1.py (UNSAT)"))

    return impls


def pareto_front(impls: list[Impl]) -> list[Impl]:
    front = []
    for a in impls:
        dominated = any(
            (b.dsps <= a.dsps and b.carry4 <= a.carry4 and b.est_lut <= a.est_lut)
            and (b.dsps < a.dsps or b.carry4 < a.carry4 or b.est_lut < a.est_lut)
            for b in impls if b != a
        )
        if not dominated:
            front.append(a)
    return sorted(front, key=lambda x: (x.dsps, x.carry4, x.est_lut))


def main():
    workloads = [
        ("gemv_relu_u4xs4 (64 MAC, T=256)", 64, 4, 4, True, 256, False, False),
        ("gemv_relu_u4xs4_sum (64 MAC, fused)", 64, 4, 4, True, 256, False, True),
        ("sys_u4_8x8_bcast (64 MAC, T=512)", 64, 4, 4, False, 512, False, False),
        ("sys_u2_240mac_bcast (240 MAC, T=113)", 240, 2, 2, False, 113, False, False),
        ("tern_u4_240mac (240 MAC, T=32)", 240, 4, 2, True, 32, True, False),
    ]
    print("=== E-Graph Pareto-Front Arithmetic Extractor (XC7Z010: 80 DSP48E1) ===")
    for w in workloads:
        front = pareto_front(saturate_layer(*w))
        print(f"\nWorkload: {w[0]}")
        for im in front:
            fit = "FIT" if im.dsps <= 80 else "OVER"
            print(f"  [{fit:4s}] {im.name:20s}  DSP={im.dsps:3d}/80  CARRY4={im.carry4:3d}  est_LUT={im.est_lut:4d}  ({im.proven_ref})")


if __name__ == "__main__":
    main()
