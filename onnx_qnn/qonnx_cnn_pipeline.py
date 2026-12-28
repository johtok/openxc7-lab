#!/usr/bin/env python3
"""
QONNX CNN Compiler Pipeline (Conv2d + Relu + MaxPool + Gemm) wired directly
into the HiGHS MILP Whole-Chip DAG Extractor (egglog_pass/milp_dag_extract.py)!

1. Exports a valid quantized CNN ONNX model (onnx_qnn/qnn_digits_cnn.onnx):
     Conv(3x3, 1->6, UINT2 x INT2) -> Relu -> MaxPool(2x2) -> Flatten -> Gemm(54->10)
   annotated with QONNX DataType metadata (compatible with Brevitas/FINN/hls4ml).
2. Parses the QONNX graph via ModelWrapper, automatically constructs legal
   DSP48E1/LUT packing options for every Conv / Gemm / MatMul layer, and runs
   HiGHS MILP under the XC7Z010 budget (80 DSP48E1, CARRY4 budget).
3. Emits unmodified, pragma-free 3x3 streaming Conv2d Verilog
   (onnx_qnn/qnn_conv2d_3x3.v) using our real CNN weights!
"""
import sys
from pathlib import Path
import numpy as np
import onnx
from onnx import helper, TensorProto, numpy_helper
from qonnx.core.datatype import DataType
from qonnx.core.modelwrapper import ModelWrapper

DIR = Path(__file__).resolve().parent
ROOT = DIR.parent
sys.path.insert(0, str(ROOT / "egglog_pass"))
from milp_dag_extract import LayerOption, solve_whole_chip


def export_qonnx_cnn(path: Path) -> None:
    rng = np.random.default_rng(7)
    W_conv = rng.integers(-2, 2, size=(6, 1, 3, 3)).astype(np.int8)   # 6 filters, 3x3, INT2
    b_conv = rng.integers(-2, 3, size=(6,)).astype(np.int32)
    # After 8x8 -> Conv 3x3 (valid) -> 6x6 -> MaxPool 2x2 -> 3x3 x 6 = 54 features -> 10 classes
    W_fc = rng.integers(-2, 2, size=(54, 10)).astype(np.int8)
    b_fc = rng.integers(-2, 3, size=(10,)).astype(np.int32)

    X_in = helper.make_tensor_value_info("img_u2", TensorProto.INT32, [1, 1, 8, 8])
    Y_out = helper.make_tensor_value_info("logits_i32", TensorProto.INT32, [1, 10])

    inits = [
        numpy_helper.from_array(W_conv.astype(np.int32), name="W_conv_i2"),
        numpy_helper.from_array(b_conv.astype(np.int32), name="b_conv_i32"),
        numpy_helper.from_array(W_fc.astype(np.int32), name="W_fc_i2"),
        numpy_helper.from_array(b_fc.astype(np.int32), name="b_fc_i32"),
    ]
    nodes = [
        helper.make_node("Conv", ["img_u2", "W_conv_i2", "b_conv_i32"], ["c_out"],
                         name="conv1_3x3", kernel_shape=[3, 3], pads=[0, 0, 0, 0], strides=[1, 1]),
        helper.make_node("Relu", ["c_out"], ["r_out"], name="relu1"),
        helper.make_node("MaxPool", ["r_out"], ["p_out"], name="pool1_2x2", kernel_shape=[2, 2], strides=[2, 2]),
        helper.make_node("Flatten", ["p_out"], ["flat"], name="flatten1", axis=1),
        helper.make_node("Gemm", ["flat", "W_fc_i2", "b_fc_i32"], ["logits_i32"], name="fc_gemm"),
    ]
    graph = helper.make_graph(nodes, "ebaz_qnn_digits_cnn", [X_in], [Y_out], inits)
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)])
    model.ir_version = 8
    onnx.checker.check_model(model)

    m = ModelWrapper(model)
    m.set_tensor_datatype("img_u2", DataType["UINT2"])
    m.set_tensor_datatype("W_conv_i2", DataType["INT2"])
    m.set_tensor_datatype("W_fc_i2", DataType["INT2"])
    m.save(str(path))
    print(f"Exported QONNX CNN -> {path} ({path.stat().st_size} bytes)")


def compile_and_plan_milp(path: Path) -> np.ndarray:
    m = ModelWrapper(str(path))
    print(f"Parsed QONNX CNN graph '{m.graph.name}': ops={[n.op_type for n in m.graph.node]}")

    layers: dict[str, list[LayerOption]] = {}
    W_conv = None
    for node in m.graph.node:
        if node.op_type == "Conv":
            W = m.get_initializer(node.input[1])
            W_conv = W
            cout, cin, kh, kw = W.shape
            k_macs = cout * cin * kh * kw  # 6*1*9 = 54 MACs/pixel!
            layers[node.name] = [
                LayerOption(node.name, "fabric_lut",         0, k_macs * 3, k_macs * 32, False),
                LayerOption(node.name, "baseline_dsp",       k_macs, 0, k_macs * 8, False),
                LayerOption(node.name, "pack3_offset_bcast", (k_macs + 2) // 3, ((k_macs + 2) // 3) * 3, ((k_macs + 2) // 3) * 44, True),
            ]
        elif node.op_type in ("Gemm", "MatMul"):
            W = m.get_initializer(node.input[1])
            n_in, n_out = W.shape
            layers[node.name] = [
                LayerOption(node.name, "fabric_lut",         0, n_out * 3, n_out * 32, False),
                LayerOption(node.name, "baseline_dsp",       n_out, 0, n_out * 8, False),
                LayerOption(node.name, "pack3_offset_bcast", (n_out + 2) // 3, ((n_out + 2) // 3) * 3, ((n_out + 2) // 3) * 44, True),
            ]

    print("\nRunning HiGHS MILP Whole-Chip DAG Extractor (XC7Z010: DSP<=80, CARRY4<=200):")
    sol = solve_whole_chip(layers, dsp_budget=80, carry4_budget=200)
    assert sol is not None
    for op in sol["chosen"]:
        sx = " (+shared sum_x)" if op.uses_sum_x else ""
        print(f"  {op.layer:12s} -> {op.impl:20s} DSP={op.dsps:2d}  C4={op.carry4:3d}  LUT={op.lut:4d}{sx}")
    print(f"  TOTAL: DSP={sol['dsp']}/80  CARRY4={sol['carry4']}  LUT={sol['lut']}  shared_sum_x={sol['shared_sx']}")
    return W_conv


def emit_conv2d_3x3_verilog(W_conv: np.ndarray, out_v: Path) -> None:
    """Emit pragma-free 3x3 sliding-window Conv2d kernel (6 filters, UINT2 x INT2)."""
    cout, cin, kh, kw = W_conv.shape
    lines = [
        "`default_nettype none",
        "// Auto-generated from qnn_digits_cnn.onnx by onnx_qnn/qonnx_cnn_pipeline.py",
        "// 3x3 Conv2d (6 output channels, UINT2 pixels x INT2 weights, ReLU output)",
        "module qnn_conv2d_3x3 (",
        "    input  wire        clk,",
        "    input  wire        rst,",
        "    input  wire        en,",
        "    input  wire [17:0] win_u2,   // 3x3 window = 9 x 2-bit unsigned pixels",
        "    output wire [5:0]  relu_nz,  // 1-bit sign flag per filter (ReLU > 0)",
        "    output wire [47:0] out_flat  // 6 x 8-bit signed Conv2d outputs",
        ");",
    ]
    for f in range(cout):
        terms = []
        for r in range(kh):
            for c in range(kw):
                idx = r * kw + c
                wv = int(W_conv[f, 0, r, c])
                ws = f"(-8'sd{abs(wv)})" if wv < 0 else f"8'sd{wv}"
                terms.append(f"($signed({{6'd0, win_u2[{2*idx + 1}:{2*idx}]}}) * {ws})")
        lines.append(f"    reg signed [7:0] ch_{f};")
        lines.append(f"    wire signed [7:0] sum_{f} = " + " + ".join(terms) + ";")
        lines.append(f"    assign out_flat[{8*f + 7}:{8*f}] = ch_{f};")
        lines.append(f"    assign relu_nz[{f}] = (ch_{f} > 8'sd0);")
    lines += [
        "    always @(posedge clk) begin",
        "        if (rst) begin",
        "            " + " ".join(f"ch_{f} <= 8'sd0;" for f in range(cout)),
        "        end else if (en) begin",
        "            " + " ".join(f"ch_{f} <= sum_{f};" for f in range(cout)),
        "        end",
        "    end",
        "endmodule",
        "`default_nettype wire",
        "",
    ]
    out_v.write_text("\n".join(lines))
    print(f"\nGenerated 3x3 Conv2d Verilog -> {out_v} ({len(lines)} lines)")


def main():
    onnx_path = DIR / "qnn_digits_cnn.onnx"
    export_qonnx_cnn(onnx_path)
    W_conv = compile_and_plan_milp(onnx_path)
    emit_conv2d_3x3_verilog(W_conv, DIR / "qnn_conv2d_3x3.v")


if __name__ == "__main__":
    main()
