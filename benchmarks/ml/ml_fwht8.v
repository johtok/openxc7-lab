`default_nettype none
// 8-point Fast Walsh-Hadamard Transform (FWHT) — 0 DSP48E1!
// Pure butterfly adds/subs (3 stages x 4 butterflies = 12 add/sub pairs).
// Exact orthogonal involution: FWHT(FWHT(x)) == 8 * x.
module ml_fwht8 (
    input  wire signed [7:0]  x0,x1,x2,x3,x4,x5,x6,x7,
    output wire signed [11:0] y0,y1,y2,y3,y4,y5,y6,y7
);
    // Stage 1
    wire signed [11:0] s1_0 = x0+x1, s1_1 = x0-x1, s1_2 = x2+x3, s1_3 = x2-x3;
    wire signed [11:0] s1_4 = x4+x5, s1_5 = x4-x5, s1_6 = x6+x7, s1_7 = x6-x7;
    // Stage 2
    wire signed [11:0] s2_0 = s1_0+s1_2, s2_1 = s1_1+s1_3, s2_2 = s1_0-s1_2, s2_3 = s1_1-s1_3;
    wire signed [11:0] s2_4 = s1_4+s1_6, s2_5 = s1_5+s1_7, s2_6 = s1_4-s1_6, s2_7 = s1_5-s1_7;
    // Stage 3
    assign y0 = s2_0 + s2_4; assign y4 = s2_0 - s2_4;
    assign y1 = s2_1 + s2_5; assign y5 = s2_1 - s2_5;
    assign y2 = s2_2 + s2_6; assign y6 = s2_2 - s2_6;
    assign y3 = s2_3 + s2_7; assign y7 = s2_3 - s2_7;
endmodule
`default_nettype wire
