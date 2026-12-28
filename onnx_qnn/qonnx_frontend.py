#!/usr/bin/env python3
"""
QONNX Frontend & Dialect Exporter for OpenXC7 Lab.
Uses fastmachinelearning/qonnx (ModelWrapper) — the same IR shared by
Brevitas, Xilinx FINN, and hls4ml — to:
  1. Export a QONNX-dialect version of qnn_digits.onnx with explicit `Quant`
     metadata (bit_width=2, signed=False/True) for activations and weights.
  2. Parse any QONNX model via ModelWrapper, extract layer shapes & bit-widths,
     and automatically select the Z3-proven DSP48E1 packing strategy.
"""
from pathlib import Path
import numpy as np
import onnx
from onnx import helper, TensorProto, numpy_helper
from qonnx.core.datatype import DataType
from qonnx.core.modelwrapper import ModelWrapper
from qonnx.util.cleanup import cleanup_model

DIR = Path(__file__).resolve().parent


def export_qonnx_dialect(src_onnx: Path, dst_qonnx: Path) -> Path:
    m = ModelWrapper(str(src_onnx))
    # Annotate tensors with QONNX-style quantization metadata (compatible with FINN/hls4ml)
    q_meta = {
        "input_u2": (2, False, 0.0, 3.0),
        "W1_i2":    (2, True, -2.0, 1.0),
        "h_u2":     (2, False, 0.0, 3.0),
        "W2_i2":    (2, True, -2.0, 1.0),
    }
    for tname, (bw, is_signed, lo, hi) in q_meta.items():
        m.set_tensor_datatype(tname, DataType[f"{'INT' if is_signed else 'UINT'}{bw}"])

    # Run QONNX standard cleanup (shape/type/const hygiene)
    m_clean = cleanup_model(m)
    m_clean.save(str(dst_qonnx))
    return dst_qonnx


def plan_from_qonnx(path: Path) -> None:
    model = ModelWrapper(str(path))
    print(f"Loaded QONNX ModelWrapper: {path.name} ({path.stat().st_size} bytes)")
    print(f"  Graph name: {model.graph.name}")
    print(f"  Nodes ({len(model.graph.node)}): {[n.op_type for n in model.graph.node]}")

    # Inspect every MatMul layer + its QONNX tensor datatypes
    total_macs = 0
    total_dsps = 0
    for node in model.graph.node:
        if node.op_type != "MatMul":
            continue
        act_name, wt_name = node.input[0], node.input[1]
        wt = model.get_initializer(wt_name)
        n_in, n_out = wt.shape
        act_dt = str(model.get_tensor_datatype(act_name))
        wt_dt = str(model.get_tensor_datatype(wt_name))

        # Match against Z3-proven OpenXC7 Lab DSP48E1 packing table
        if "UINT2" in act_dt and "INT2" in wt_dt and n_in <= 113:
            groups = n_out // 3
            leftover = n_out % 3
            pass_flag = "xilinx_dsp_pack -offset-bcast -max-accum 113"
            rule = "pack3_offset_u2_bcast (Z3 UNSAT, 146.2 ms)"
        elif "UINT4" in act_dt and "INT4" in wt_dt and n_in <= 546:
            groups = n_out // 2
            leftover = n_out % 2
            pass_flag = "xilinx_dsp_pack -max-accum 546"
            rule = "pack2_u4xs4_pacc (Z3 UNSAT, 86.5 ms)"
        elif "UINT4" in act_dt and "UINT4" in wt_dt and n_in <= 582:
            groups = n_out // 2
            leftover = n_out % 2
            pass_flag = "xilinx_dsp_pack -max-accum 582"
            rule = "pack2_u4_pacc (Z3 UNSAT, 30.6 ms)"
        else:
            groups, leftover = n_out, 0
            pass_flag = "synth_xilinx default"
            rule = "1 DSP/MAC fallback"

        total_macs += n_out
        total_dsps += groups
        print(f"\n  Layer '{node.name}': {n_in} -> {n_out}  (act={act_dt}, wt={wt_dt})")
        print(f"    Selected rule: {rule}")
        print(f"    Yosys pass:    {pass_flag}")
        print(f"    DSP48E1 plan:  {groups} packed DSP48E1 + {leftover} leftover MAC (saves {n_out - groups - leftover} DSPs)")

    print(f"\nQONNX TOTAL: {total_macs} parallel MACs -> {total_dsps} packed DSP48E1 (XC7Z010 budget: 80 DSP48E1)")


def main():
    src = DIR / "qnn_digits.onnx"
    dst = DIR / "qnn_digits_qonnx.onnx"
    export_qonnx_dialect(src, dst)
    plan_from_qonnx(dst)


if __name__ == "__main__":
    main()
