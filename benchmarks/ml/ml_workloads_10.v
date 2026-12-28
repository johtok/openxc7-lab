`default_nettype none
// 1. Keyword-Spotting (KWS) 1D-CNN PE: 8-tap INT4 x INT4 + bias + ReLU
module ml_kws_conv1d (
    input  wire clk, rst, en,
    input  wire signed [3:0] x0,x1,x2,x3,x4,x5,x6,x7,
    input  wire signed [3:0] w0,w1,w2,w3,w4,w5,w6,w7,
    input  wire signed [11:0] bias,
    output reg  signed [11:0] y
);
    wire signed [11:0] acc = (x0*w0)+(x1*w1)+(x2*w2)+(x3*w3)+(x4*w4)+(x5*w5)+(x6*w6)+(x7*w7)+bias;
    always @(posedge clk) begin
        if (rst) y <= 12'sd0;
        else if (en) y <= (acc > 12'sd0) ? acc : 12'sd0;
    end
endmodule

// 2. Tiny 2-Head Transformer Attention Score PE: Q.K^T (2 heads x d_k=4, INT4 x INT4)
module ml_attn_score (
    input  wire clk, rst, en,
    input  wire signed [3:0] q0_0,q0_1,q0_2,q0_3, k0_0,k0_1,k0_2,k0_3,
    input  wire signed [3:0] q1_0,q1_1,q1_2,q1_3, k1_0,k1_1,k1_2,k1_3,
    output reg  signed [9:0] score0, score1
);
    always @(posedge clk) begin
        if (rst) begin score0 <= 10'sd0; score1 <= 10'sd0; end
        else if (en) begin
            score0 <= (q0_0*k0_0)+(q0_1*k0_1)+(q0_2*k0_2)+(q0_3*k0_3);
            score1 <= (q1_0*k1_0)+(q1_1*k1_1)+(q1_2*k1_2)+(q1_3*k1_3);
        end
    end
endmodule

// 3. Piecewise-Linear Softmax Approximator (4-lane INT8 -> max-shift + PWL exp)
module ml_softmax_pwl (
    input  wire clk, rst, en,
    input  wire signed [7:0] x0, x1, x2, x3,
    output reg  [7:0] p0, p1, p2, p3
);
    wire signed [7:0] m01 = (x0 >= x1) ? x0 : x1;
    wire signed [7:0] m23 = (x2 >= x3) ? x2 : x3;
    wire signed [7:0] mx  = (m01 >= m23) ? m01 : m23;
    function [7:0] exp_pwl(input signed [7:0] d); // d <= 0
        reg signed [8:0] t;
        begin
            t = 9'sd128 + d;
            exp_pwl = (t <= 9'sd0) ? 8'd1 : (t > 9'sd255 ? 8'd255 : t[7:0]);
        end
    endfunction
    always @(posedge clk) begin
        if (rst) begin p0<=0; p1<=0; p2<=0; p3<=0; end
        else if (en) begin
            p0 <= exp_pwl(x0 - mx);
            p1 <= exp_pwl(x1 - mx);
            p2 <= exp_pwl(x2 - mx);
            p3 <= exp_pwl(x3 - mx);
        end
    end
endmodule

// 4. Integer LayerNorm / Mean-Center + Power-of-2 Scale (4-lane INT8)
module ml_layernorm_int (
    input  wire clk, rst, en,
    input  wire signed [7:0] x0, x1, x2, x3,
    output reg  signed [8:0] y0, y1, y2, y3
);
    wire signed [9:0] sum = x0 + x1 + x2 + x3;
    wire signed [7:0] mean = sum >>> 2;
    always @(posedge clk) begin
        if (rst) begin y0<=0; y1<=0; y2<=0; y3<=0; end
        else if (en) begin
            y0 <= x0 - mean; y1 <= x1 - mean;
            y2 <= x2 - mean; y3 <= x3 - mean;
        end
    end
endmodule

// 5. Depthwise-Separable 3x3 Conv2D PE (UINT4 x INT4 + ReLU)
module ml_dwconv3x3 (
    input  wire clk, rst, en,
    input  wire [3:0] a0,a1,a2,a3,a4,a5,a6,a7,a8,
    input  wire signed [3:0] w0,w1,w2,w3,w4,w5,w6,w7,w8,
    output reg  signed [11:0] y
);
    wire signed [11:0] s =
        ($signed({1'b0,a0})*w0) + ($signed({1'b0,a1})*w1) + ($signed({1'b0,a2})*w2) +
        ($signed({1'b0,a3})*w3) + ($signed({1'b0,a4})*w4) + ($signed({1'b0,a5})*w5) +
        ($signed({1'b0,a6})*w6) + ($signed({1'b0,a7})*w7) + ($signed({1'b0,a8})*w8);
    always @(posedge clk) begin
        if (rst) y <= 12'sd0;
        else if (en) y <= (s > 12'sd0) ? s : 12'sd0;
    end
endmodule

// 6. Pointwise 1x1 Conv2D (4->4 channels, UINT2 x INT2 — DSP48E1 pack target!)
module ml_pwconv1x1 (
    input  wire clk, rst, en,
    input  wire [1:0] x0, x1, x2, x3,
    input  wire signed [1:0] w00,w01,w02,w03, w10,w11,w12,w13, w20,w21,w22,w23, w30,w31,w32,w33,
    output reg  signed [6:0] y0, y1, y2, y3
);
    always @(posedge clk) begin
        if (rst) begin y0<=0; y1<=0; y2<=0; y3<=0; end
        else if (en) begin
            y0 <= ($signed({1'b0,x0})*w00)+($signed({1'b0,x1})*w01)+($signed({1'b0,x2})*w02)+($signed({1'b0,x3})*w03);
            y1 <= ($signed({1'b0,x0})*w10)+($signed({1'b0,x1})*w11)+($signed({1'b0,x2})*w12)+($signed({1'b0,x3})*w13);
            y2 <= ($signed({1'b0,x0})*w20)+($signed({1'b0,x1})*w21)+($signed({1'b0,x2})*w22)+($signed({1'b0,x3})*w23);
            y3 <= ($signed({1'b0,x0})*w30)+($signed({1'b0,x1})*w31)+($signed({1'b0,x2})*w32)+($signed({1'b0,x3})*w33);
        end
    end
endmodule

// 7. Quantized GRU Gate Cell (INT4 piecewise hard-sigmoid + interpolation)
module ml_gru_gate (
    input  wire clk, rst, en,
    input  wire signed [3:0] h_prev, h_cand, z_in,
    output reg  signed [7:0] h_next
);
    wire signed [5:0] z_s = z_in + 6'sd4;
    wire [3:0] z_q = (z_s <= 6'sd0) ? 4'd0 : (z_s >= 6'sd8 ? 4'd8 : z_s[3:0]);
    wire signed [8:0] mix = ($signed({1'b0, 4'd8 - z_q}) * h_prev) + ($signed({1'b0, z_q}) * h_cand);
    always @(posedge clk) begin
        if (rst) h_next <= 8'sd0;
        else if (en) h_next <= mix >>> 3;
    end
endmodule

// 8. Fused INT32 -> INT8 Requantization + Symmetric Clipping
module ml_mlp_requant (
    input  wire clk, rst, en,
    input  wire signed [31:0] acc, bias,
    input  wire [4:0]  shift,
    output reg  signed [7:0] q_out
);
    wire signed [31:0] shifted = (acc + bias) >>> shift;
    always @(posedge clk) begin
        if (rst) q_out <= 8'sd0;
        else if (en) q_out <= (shifted > 32'sd127) ? 8'sd127 : (shifted < -32'sd128 ? -8'sd128 : shifted[7:0]);
    end
endmodule

// 9. Streaming 2x2 MaxPool (signed INT8 tree)
module ml_maxpool2x2 (
    input  wire clk, rst, en,
    input  wire signed [7:0] a, b, c, d,
    output reg  signed [7:0] y
);
    wire signed [7:0] m0 = (a >= b) ? a : b;
    wire signed [7:0] m1 = (c >= d) ? c : d;
    always @(posedge clk) begin
        if (rst) y <= 8'sd0;
        else if (en) y <= (m0 >= m1) ? m0 : m1;
    end
endmodule

// 10. 16-input BNN XNOR-Popcount + Sign Activation (pop4/pop5 target!)
module ml_bnn_xnor_pop16 (
    input  wire clk, rst, en,
    input  wire [15:0] x, w,
    output reg  [4:0]  pop,
    output reg         act
);
    wire [15:0] xn = ~(x ^ w);
    wire [2:0] s0 = xn[0]+xn[1]+xn[2]+xn[3];
    wire [2:0] s1 = xn[4]+xn[5]+xn[6]+xn[7];
    wire [2:0] s2 = xn[8]+xn[9]+xn[10]+xn[11];
    wire [2:0] s3 = xn[12]+xn[13]+xn[14]+xn[15];
    wire [4:0] total = s0 + s1 + s2 + s3;
    always @(posedge clk) begin
        if (rst) begin pop <= 5'd0; act <= 1'b0; end
        else if (en) begin pop <= total; act <= (total >= 5'd8); end
    end
endmodule
`default_nettype wire
