#!/usr/bin/env python3
"""
ONNX-to-Verilog Compiler for EBAZ4205 (XC7Z010CLG400-1).
Parses a real quantized .onnx model (MatMul -> Add -> Relu -> Div -> Clip ->
MatMul -> Add -> ArgMax), emits unmodified pragma-free Verilog suitable for
automatic packing by Yosys xilinx_dsp_pack.so (3x UINT2xINT2 per DSP48E1!),
and generates the EMIOGPIO silicon wrapper embedding 16 real held-out digits.
"""
import json
from pathlib import Path
import numpy as np
import onnx
from onnx import numpy_helper

DIR = Path(__file__).resolve().parent
ROOT = DIR.parent


def sv_s2(v: int) -> str:
    v = int(v)
    if v < 0:
        return f"-2'sd{abs(v)}"
    return f"2'sd{v}"


def sv_s10(v: int) -> str:
    v = int(v)
    if v < 0:
        return f"-10'sd{abs(v)}"
    return f"10'sd{v}"


def main():
    model = onnx.load(str(DIR / "qnn_digits.onnx"))
    onnx.checker.check_model(model)
    inits = {t.name: numpy_helper.to_array(t) for t in model.graph.initializer}
    ops = [n.op_type for n in model.graph.node]
    print(f"Loaded ONNX graph '{model.graph.name}': ops={ops}")

    W1 = inits["W1_i2"]   # (64, 15)
    b1 = inits["b1_i32"]  # (15,)
    div1 = int(inits["div1_i32"][0])
    rshift1 = int(np.log2(div1))
    W2 = inits["W2_i2"]   # (15, 10)
    b2 = inits["b2_i32"]  # (10,)
    n_in, n_h = W1.shape
    n_out = W2.shape[1]
    assert n_in <= 85 and n_h <= 85, "Exceeds Z3-proven pack3_u2xs2_pacc T_max=85!"

    vecs = json.loads((DIR / "test_vectors.json").read_text())
    samples = vecs["samples"]

    # 1. Emit unmodified, pragma-free ONNX-compiled accelerator (qnn_accel.v)
    lines = [
        "`default_nettype none",
        f"// Auto-generated from qnn_digits.onnx by onnx_qnn/onnx_to_verilog.py",
        f"// Architecture: {n_in} -> {n_h} (ReLU+Clip UINT2) -> {n_out} (ArgMax)",
        f"// ZERO manual DSP48E1 instantiations or pragmas — packed by xilinx_dsp_pack.so!",
        "module qnn_accel (",
        "    input  wire        clk,",
        "    input  wire        rst,",
        "    input  wire        start,",
        "    input  wire [3:0]  sample_idx,",
        "    output reg  [3:0]  pred_class = 4'd0,",
        "    output reg  [15:0] logit_sig  = 16'd0,",
        "    output reg         done       = 1'b0",
        ");",
        "    // State machine: IDLE(0) -> L1(1) -> ACT(2) -> L2(3) -> ARGMAX(4) -> DONE(5)",
        "    localparam [2:0] S_IDLE=0, S_L1=1, S_ACT=2, S_L2=3, S_ARG=4, S_DONE=5;",
        "    reg [2:0] state = S_IDLE;",
        "    reg [6:0] step  = 7'd0;",
        "",
        "    // Embedded held-out test digit ROM (16 samples x 64 UINT2 pixels)",
        "    reg [1:0] cur_pix;",
        "    always @(*) begin",
        "        case ({sample_idx, step[5:0]})",
    ]
    for s in samples:
        si = s["idx"]
        for p_idx, pv in enumerate(s["pixels_u2"]):
            lines.append(f"            10'd{si * 64 + p_idx}: cur_pix = 2'd{pv};")
    lines += [
        "            default: cur_pix = 2'd0;",
        "        endcase",
        "    end",
        "",
        "    // Layer 1 weight ROM: 15 signed INT2 weights per input index",
    ]
    for j in range(n_h):
        lines.append(f"    reg signed [1:0] w1_{j};")
    lines.append("    always @(*) begin")
    lines.append("        case (step[5:0])")
    for i in range(n_in):
        asgns = " ".join(f"w1_{j}={sv_s2(W1[i, j])};" for j in range(n_h))
        lines.append(f"            6'd{i}: begin {asgns} end")
    lines.append("            default: begin " + " ".join(f"w1_{j}=2'sd0;" for j in range(n_h)) + " end")
    lines.append("        endcase")
    lines.append("    end")
    lines.append("")
    lines.append("    // Layer 1 MACs (unmodified, pragma-free -> packed 3x per DSP48E1 by xilinx_dsp_pack.so!)")
    lines.append("    wire l1_rst = rst || (state == S_IDLE);")
    lines.append("    wire l1_en  = (state == S_L1);")
    for j in range(n_h):
        lines.append(f"    reg  signed [9:0] acc1_{j};")
        lines.append(f"    wire signed [4:0] p1_{j} = $signed({{1'b0, cur_pix}}) * w1_{j};")
    lines.append("    always @(posedge clk) begin")
    lines.append("        if (l1_rst) begin")
    lines.append("            " + " ".join(f"acc1_{j} <= 10'sd0;" for j in range(n_h)))
    lines.append("        end else if (l1_en) begin")
    lines.append("            " + " ".join(f"acc1_{j} <= acc1_{j} + p1_{j};" for j in range(n_h)))
    lines.append("        end")
    lines.append("    end")
    lines.append("")
    lines.append("    // Hidden activation registers (ReLU + rshift + clip UINT2 [0..3])")
    for j in range(n_h):
        lines.append(f"    reg [1:0] h_reg_{j};")
    lines.append("    reg [1:0] cur_h;")
    lines.append("    always @(*) begin")
    lines.append("        case (step[3:0])")
    for j in range(n_h):
        lines.append(f"            4'd{j}: cur_h = h_reg_{j};")
    lines.append("            default: cur_h = 2'd0;")
    lines.append("        endcase")
    lines.append("    end")
    lines.append("")
    lines.append("    // Layer 2 weight ROM: 10 signed INT2 weights per hidden index")
    for k in range(n_out):
        lines.append(f"    reg signed [1:0] w2_{k};")
    lines.append("    always @(*) begin")
    lines.append("        case (step[3:0])")
    for j in range(n_h):
        asgns = " ".join(f"w2_{k}={sv_s2(W2[j, k])};" for k in range(n_out))
        lines.append(f"            4'd{j}: begin {asgns} end")
    lines.append("            default: begin " + " ".join(f"w2_{k}=2'sd0;" for k in range(n_out)) + " end")
    lines.append("        endcase")
    lines.append("    end")
    lines.append("")
    lines.append("    // Layer 2 MACs (unmodified, pragma-free -> packed 3x per DSP48E1 by xilinx_dsp_pack.so!)")
    lines.append("    wire l2_rst = rst || (state == S_IDLE);")
    lines.append("    wire l2_en  = (state == S_L2);")
    for k in range(n_out):
        lines.append(f"    reg  signed [9:0] acc2_{k};")
        lines.append(f"    wire signed [4:0] p2_{k} = $signed({{1'b0, cur_h}}) * w2_{k};")
    lines.append("    always @(posedge clk) begin")
    lines.append("        if (l2_rst) begin")
    lines.append("            " + " ".join(f"acc2_{k} <= 10'sd0;" for k in range(n_out)))
    lines.append("        end else if (l2_en) begin")
    lines.append("            " + " ".join(f"acc2_{k} <= acc2_{k} + p2_{k};" for k in range(n_out)))
    lines.append("        end")
    lines.append("    end")
    lines.append("")
    # Add biases after accumulation + ReLU/clip + ArgMax
    lines.append("    // Post-accumulation biases & exact ArgMax")
    for k in range(n_out):
        lines.append(f"    wire signed [10:0] logit_{k} = acc2_{k} + {sv_s10(b2[k])};")
    lines += [
        "    reg [3:0] best_c;",
        "    reg signed [10:0] best_v;",
        "    always @(*) begin",
        "        best_c = 4'd0; best_v = logit_0;",
    ]
    for k in range(1, n_out):
        lines.append(f"        if (logit_{k} > best_v) begin best_v = logit_{k}; best_c = 4'd{k}; end")
    lines += [
        "    end",
        "",
        "    // Fold all 10 logits into a 16-bit exact verification signature",
        "    wire [15:0] sig_comb =",
    ]
    sig_terms = [f"({{5'd0, logit_{k}[10:0]}} ^ ({{11'd0, logit_{k}[4:0]}} << {k % 6}))" for k in range(n_out)]
    lines.append("        " + " ^\n        ".join(sig_terms) + ";")
    lines += [
        "",
        "    // Control FSM",
        "    always @(posedge clk) begin",
        "        if (rst) begin",
        "            state <= S_IDLE; step <= 7'd0; done <= 1'b0;",
        "            pred_class <= 4'd0; logit_sig <= 16'd0;",
    ]
    lines.append("            " + " ".join(f"h_reg_{j} <= 2'd0;" for j in range(n_h)))
    lines += [
        "        end else begin",
        "            case (state)",
        "                S_IDLE: begin",
        "                    done <= 1'b0; step <= 7'd0;",
        "                    if (start) state <= S_L1;",
        "                end",
        "                S_L1: begin",
        f"                    if (step == 7'd{n_in - 1}) begin",
        "                        step <= 7'd0; state <= S_ACT;",
        "                    end else step <= step + 7'd1;",
        "                end",
        "                S_ACT: begin",
    ]
    for j in range(n_h):
        lines.append(
            f"                    if (acc1_{j} + {sv_s10(b1[j])} <= 0) h_reg_{j} <= 2'd0;"
        )
        if rshift1 > 0:
            lines.append(
                f"                    else if (((acc1_{j} + {sv_s10(b1[j])}) >> {rshift1}) >= 3) h_reg_{j} <= 2'd3;"
            )
            lines.append(
                f"                    else h_reg_{j} <= ((acc1_{j} + {sv_s10(b1[j])}) >> {rshift1}) & 2'd3;"
            )
        else:
            lines.append(
                f"                    else if ((acc1_{j} + {sv_s10(b1[j])}) >= 3) h_reg_{j} <= 2'd3;"
            )
            lines.append(
                f"                    else h_reg_{j} <= (acc1_{j} + {sv_s10(b1[j])}) & 2'd3;"
            )
    lines += [
        "                    step <= 7'd0; state <= S_L2;",
        "                end",
        "                S_L2: begin",
        f"                    if (step == 7'd{n_h - 1}) begin",
        "                        step <= 7'd0; state <= S_ARG;",
        "                    end else step <= step + 7'd1;",
        "                end",
        "                S_ARG: begin",
        "                    pred_class <= best_c;",
        "                    logit_sig  <= sig_comb;",
        "                    done       <= 1'b1;",
        "                    state      <= S_DONE;",
        "                end",
        "                S_DONE: begin",
        "                    if (!start) state <= S_IDLE;",
        "                end",
        "                default: state <= S_IDLE;",
        "            endcase",
        "        end",
        "    end",
        "endmodule",
        "`default_nettype wire",
        "",
    ]

    acc_path = DIR / "qnn_accel.v"
    acc_path.write_text("\n".join(lines))
    print(f"Generated pragma-free Verilog -> {acc_path} ({len(lines)} lines)")

    # 2. Compute exact golden signatures for all 16 samples
    golden_rows = []
    for s in samples:
        lg = s["logits"]
        sig = 0
        for k, lv in enumerate(lg):
            u11 = lv & 0x7FF
            u5 = lv & 0x1F
            sig ^= u11 ^ ((u5 << (k % 6)) & 0xFFFF)
        emio = ((1 << 31) | (0b011 << 28) | ((sig & 0xFFFF) << 12) | ((s["expected_pred"] & 0xF) << 8))
        golden_rows.append({"idx": s["idx"], "label": s["label"], "pred": s["expected_pred"], "sig": f"0x{sig:04x}", "emio": f"0x{emio:08x}"})
    (DIR / "golden_emio.json").write_text(json.dumps(golden_rows, indent=2))
    print(f"Saved golden EMIO signatures -> {DIR / 'golden_emio.json'}")

    # 3. Emit EMIOGPIO silicon wrapper (hardware/wrapper/ebaz_gpio_qnn.v)
    wrap = """`default_nettype none
// EBAZ4205 EMIOGPIO shell for live ONNX-compiled quantized neural network!
//   gpio_out[2]   -> rst
//   gpio_out[3]   -> start
//   gpio_out[7:4] -> sample_idx (0..15 held-out handwritten digits)
//   gpio_in[11:8] <- pred_class (0..9)
//   gpio_in[27:12]<- 16-bit logit_sig (exact verification over all 10 logits)
//   gpio_in[30:28]<- 3'b011 magic marker
//   gpio_in[31]   <- done
module ebaz_gpio_qnn (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    wire [63:0] gpio_in, gpio_out, gpio_tn;
    wire [3:0]  fclk;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;
    wire [3:0]  pred_class;
    wire [15:0] logit_sig;
    wire        done;

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[7:2]   = 6'b0;
    assign gpio_in[11:8]  = pred_class;
    assign gpio_in[27:12] = logit_sig;
    assign gpio_in[30:28] = 3'b011;
    assign gpio_in[31]    = done;
    assign gpio_in[63:32] = 32'b0;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));
    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk),
        .MAXIGP0ACLK(fclk0_buf),
        .EMIOUART0RX(uart_rx),
        .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0),
        .EMIOUART0DSRN(1'b1),
        .EMIOUART0DCDN(1'b1),
        .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in),
        .EMIOGPIOO(gpio_out),
        .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk),
        .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),
        .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd),
        .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0),
        .EMIOENET0GMIICOL(1'b0),
        .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOENET0MDIOI(mdio_in),
        .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn)
    );

    qnn_accel u_qnn (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sample_idx(gpio_out[7:4]),
        .pred_class(pred_class),
        .logit_sig(logit_sig),
        .done(done)
    );
endmodule
`default_nettype wire
"""
    wrap_path = ROOT / "hardware/wrapper/ebaz_gpio_qnn.v"
    wrap_path.write_text(wrap)
    print(f"Generated hardware wrapper -> {wrap_path}")


if __name__ == "__main__":
    main()
