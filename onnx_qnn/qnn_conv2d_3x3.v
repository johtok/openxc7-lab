`default_nettype none
// Auto-generated from qnn_digits_cnn.onnx by onnx_qnn/qonnx_cnn_pipeline.py
// 3x3 Conv2d (6 output channels, UINT2 pixels x INT2 weights, ReLU output)
module qnn_conv2d_3x3 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [17:0] win_u2,   // 3x3 window = 9 x 2-bit unsigned pixels
    output wire [5:0]  relu_nz,  // 1-bit sign flag per filter (ReLU > 0)
    output wire [47:0] out_flat  // 6 x 8-bit signed Conv2d outputs
);
    reg signed [7:0] ch_0;
    wire signed [7:0] sum_0 = ($signed({6'd0, win_u2[1:0]}) * 8'sd1) + ($signed({6'd0, win_u2[3:2]}) * 8'sd0) + ($signed({6'd0, win_u2[5:4]}) * 8'sd0) + ($signed({6'd0, win_u2[7:6]}) * 8'sd1) + ($signed({6'd0, win_u2[9:8]}) * 8'sd0) + ($signed({6'd0, win_u2[11:10]}) * 8'sd1) + ($signed({6'd0, win_u2[13:12]}) * 8'sd1) + ($signed({6'd0, win_u2[15:14]}) * (-8'sd2)) + ($signed({6'd0, win_u2[17:16]}) * (-8'sd2));
    assign out_flat[7:0] = ch_0;
    assign relu_nz[0] = (ch_0 > 8'sd0);
    reg signed [7:0] ch_1;
    wire signed [7:0] sum_1 = ($signed({6'd0, win_u2[1:0]}) * (-8'sd1)) + ($signed({6'd0, win_u2[3:2]}) * (-8'sd1)) + ($signed({6'd0, win_u2[5:4]}) * 8'sd1) + ($signed({6'd0, win_u2[7:6]}) * 8'sd1) + ($signed({6'd0, win_u2[9:8]}) * (-8'sd2)) + ($signed({6'd0, win_u2[11:10]}) * (-8'sd1)) + ($signed({6'd0, win_u2[13:12]}) * 8'sd1) + ($signed({6'd0, win_u2[15:14]}) * (-8'sd2)) + ($signed({6'd0, win_u2[17:16]}) * 8'sd1);
    assign out_flat[15:8] = ch_1;
    assign relu_nz[1] = (ch_1 > 8'sd0);
    reg signed [7:0] ch_2;
    wire signed [7:0] sum_2 = ($signed({6'd0, win_u2[1:0]}) * (-8'sd2)) + ($signed({6'd0, win_u2[3:2]}) * (-8'sd1)) + ($signed({6'd0, win_u2[5:4]}) * 8'sd1) + ($signed({6'd0, win_u2[7:6]}) * (-8'sd1)) + ($signed({6'd0, win_u2[9:8]}) * (-8'sd1)) + ($signed({6'd0, win_u2[11:10]}) * (-8'sd1)) + ($signed({6'd0, win_u2[13:12]}) * 8'sd0) + ($signed({6'd0, win_u2[15:14]}) * (-8'sd1)) + ($signed({6'd0, win_u2[17:16]}) * 8'sd1);
    assign out_flat[23:16] = ch_2;
    assign relu_nz[2] = (ch_2 > 8'sd0);
    reg signed [7:0] ch_3;
    wire signed [7:0] sum_3 = ($signed({6'd0, win_u2[1:0]}) * (-8'sd1)) + ($signed({6'd0, win_u2[3:2]}) * (-8'sd1)) + ($signed({6'd0, win_u2[5:4]}) * 8'sd0) + ($signed({6'd0, win_u2[7:6]}) * 8'sd0) + ($signed({6'd0, win_u2[9:8]}) * 8'sd0) + ($signed({6'd0, win_u2[11:10]}) * 8'sd0) + ($signed({6'd0, win_u2[13:12]}) * 8'sd1) + ($signed({6'd0, win_u2[15:14]}) * 8'sd1) + ($signed({6'd0, win_u2[17:16]}) * 8'sd1);
    assign out_flat[31:24] = ch_3;
    assign relu_nz[3] = (ch_3 > 8'sd0);
    reg signed [7:0] ch_4;
    wire signed [7:0] sum_4 = ($signed({6'd0, win_u2[1:0]}) * 8'sd0) + ($signed({6'd0, win_u2[3:2]}) * 8'sd0) + ($signed({6'd0, win_u2[5:4]}) * (-8'sd1)) + ($signed({6'd0, win_u2[7:6]}) * 8'sd1) + ($signed({6'd0, win_u2[9:8]}) * (-8'sd1)) + ($signed({6'd0, win_u2[11:10]}) * (-8'sd2)) + ($signed({6'd0, win_u2[13:12]}) * 8'sd1) + ($signed({6'd0, win_u2[15:14]}) * (-8'sd2)) + ($signed({6'd0, win_u2[17:16]}) * 8'sd1);
    assign out_flat[39:32] = ch_4;
    assign relu_nz[4] = (ch_4 > 8'sd0);
    reg signed [7:0] ch_5;
    wire signed [7:0] sum_5 = ($signed({6'd0, win_u2[1:0]}) * 8'sd0) + ($signed({6'd0, win_u2[3:2]}) * (-8'sd2)) + ($signed({6'd0, win_u2[5:4]}) * (-8'sd2)) + ($signed({6'd0, win_u2[7:6]}) * (-8'sd1)) + ($signed({6'd0, win_u2[9:8]}) * (-8'sd2)) + ($signed({6'd0, win_u2[11:10]}) * (-8'sd2)) + ($signed({6'd0, win_u2[13:12]}) * 8'sd0) + ($signed({6'd0, win_u2[15:14]}) * 8'sd1) + ($signed({6'd0, win_u2[17:16]}) * (-8'sd1));
    assign out_flat[47:40] = ch_5;
    assign relu_nz[5] = (ch_5 > 8'sd0);
    always @(posedge clk) begin
        if (rst) begin
            ch_0 <= 8'sd0; ch_1 <= 8'sd0; ch_2 <= 8'sd0; ch_3 <= 8'sd0; ch_4 <= 8'sd0; ch_5 <= 8'sd0;
        end else if (en) begin
            ch_0 <= sum_0; ch_1 <= sum_1; ch_2 <= sum_2; ch_3 <= sum_3; ch_4 <= sum_4; ch_5 <= sum_5;
        end
    end
endmodule
`default_nettype wire
