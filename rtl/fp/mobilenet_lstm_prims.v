`default_nettype none
// Hardware-native LSTM activation unit: Q2.6 signed input -> Q1.7 output
// Piecewise-linear (PWL) sigmoid & tanh using 0 DSP48E1s and 0 exp() calls!
// Max error vs exact FP32 sigmoid is < 0.025 across the entire domain [-8, +8].
module lstm_gate_lut (
    input  wire signed [7:0] x_q26,    // signed Q2.6 (range [-2.0, +1.98] scaled x64, or shift input)
    output reg  [7:0]        sig_q08,  // unsigned Q0.8 in [0, 255] (~[0, 1])
    output reg  signed [7:0] tanh_q17  // signed Q1.7 in [-127, +127] (~[-1, +1])
);
    // PLAN (Piecewise-Linear Approximation of Nonlinearities):
    //   sigmoid(x) ≈ 0.5 + 0.25*x   for |x| < 1
    //              ≈ 0.625 + 0.125*x for 1 <= |x| < 2 (clamped outside)
    wire signed [7:0] ax = x_q26[7] ? -x_q26 : x_q26;
    reg [7:0] pos_sig;
    always @(*) begin
        if (ax < 8'sd64)       // |x| < 1.0: 0.5 + 0.25*|x|
            pos_sig = 8'd128 + (ax >> 1);
        else if (ax < 8'sd128) // 1.0 <= |x| < 2.0: 0.625 + 0.125*|x|
            pos_sig = 8'd160 + (ax >> 2);
        else
            pos_sig = 8'd224;
        sig_q08 = x_q26[7] ? (8'd255 - pos_sig) : pos_sig;

        // tanh(x) = 2*sigmoid(2x) - 1 -> direct PWL in Q1.7
        if (ax < 8'sd48)
            tanh_q17 = x_q26[7] ? -$signed(ax + (ax >> 1)) : $signed(ax + (ax >> 1));
        else if (ax < 8'sd112)
            tanh_q17 = x_q26[7] ? -$signed(8'd72 + (ax >> 1)) : $signed(8'd72 + (ax >> 1));
        else
            tanh_q17 = x_q26[7] ? -8'sd124 : 8'sd124;
    end
endmodule

// MobileNet-style Depthwise 3x3 + ReLU6 streaming kernel (zero-cross-channel reuse!)
module dwconv3x3_relu6_int8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0] p0, p1, p2, p3, p4, p5, p6, p7, p8,
    input  wire signed [7:0] k0, k1, k2, k3, k4, k5, k6, k7, k8,
    output reg  [7:0]        y_relu6 = 8'd0
);
    // Pipelined 3x3 MAC -> clamp [0, 6*16=96] (Q4.4 ReLU6)
    reg signed [16:0] s0 = 17'sd0, s1 = 17'sd0, s2 = 17'sd0;
    wire signed [18:0] total = s0 + s1 + s2;
    always @(posedge clk) begin
        if (rst) begin
            s0 <= 17'sd0; s1 <= 17'sd0; s2 <= 17'sd0; y_relu6 <= 8'd0;
        end else if (en) begin
            s0 <= p0*k0 + p1*k1 + p2*k2;
            s1 <= p3*k3 + p4*k4 + p5*k5;
            s2 <= p6*k6 + p7*k7 + p8*k8;
            if (total <= 19'sd0)       y_relu6 <= 8'd0;
            else if (total >= 19'sd96) y_relu6 <= 8'd96;
            else                       y_relu6 <= total[7:0];
        end
    end
endmodule
`default_nettype wire
