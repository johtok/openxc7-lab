`default_nettype none
// 3-stage pipelined MXFP4 (E8M0 + B x E2M1) block dot-product using R_FP4_LUT_FOLD.
// Breaks the 8-input sequential s1 -> sum_q42 adder tree into:
//   Stage 1: s1[0..7] <= p[2k] + p[2k+1]           (2-input add)
//   Stage 2: s2[0..1] <= (s1[0]+s1[1])+(s1[2]+s1[3]),
//                        (s1[4]+s1[5])+(s1[6]+s1[7]) (balanced 4-input add)
//   Stage 3: sum_q42  <= s2[0] + s2[1]             (2-input add)
// Zero DSP48E1, zero multiplier CARRY4, bit-exact with mxfp4_dot_blk_lut.
module mxfp4_dot_blk_lut_p3 #(
    parameter integer B = 16
) (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [7:0]             exp_a,
    input  wire [7:0]             exp_b,
    input  wire [4*B-1:0]         a_vec,
    input  wire [4*B-1:0]         b_vec,
    output reg  signed [15:0]     sum_q42 = 16'sd0,
    output reg  signed [9:0]      exp_out = 10'sd0
);
    wire signed [8:0] p [0:B-1];
    genvar i;
    generate
        for (i = 0; i < B; i = i + 1) begin : g_mul
            fp4_e2m1_mul_lut u_m (.a(a_vec[4*i +: 4]), .b(b_vec[4*i +: 4]), .p_q42(p[i]));
        end
    endgenerate

    reg signed [9:0]  s1 [0:7];
    reg signed [11:0] s2_0 = 12'sd0, s2_1 = 12'sd0;
    reg signed [9:0]  exp_d1 = 10'sd0, exp_d2 = 10'sd0;
    integer k;
    always @(posedge clk) begin
        if (rst) begin
            for (k = 0; k < 8; k = k + 1) s1[k] <= 10'sd0;
            s2_0 <= 12'sd0;
            s2_1 <= 12'sd0;
            sum_q42 <= 16'sd0;
            exp_d1 <= 10'sd0;
            exp_d2 <= 10'sd0;
            exp_out <= 10'sd0;
        end else if (en) begin
            for (k = 0; k < 8; k = k + 1)
                s1[k] <= p[2*k] + p[2*k + 1];
            s2_0 <= ($signed(s1[0]) + $signed(s1[1])) + ($signed(s1[2]) + $signed(s1[3]));
            s2_1 <= ($signed(s1[4]) + $signed(s1[5])) + ($signed(s1[6]) + $signed(s1[7]));
            sum_q42 <= $signed(s2_0) + $signed(s2_1);
            exp_d1 <= $signed({2'b00, exp_a}) + $signed({2'b00, exp_b}) - 10'sd256;
            exp_d2 <= exp_d1;
            exp_out <= exp_d2;
        end
    end
endmodule
`default_nettype wire
