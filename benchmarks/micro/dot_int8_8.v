`default_nettype none
module dot_int8_8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [63:0] a_vec,
    input  wire signed [63:0] b_vec,
    output reg  signed [31:0] acc
);
    reg signed [15:0] p0, p1, p2, p3, p4, p5, p6, p7;
    reg signed [16:0] s0, s1, s2, s3;
    reg signed [17:0] t0, t1;
    reg signed [18:0] sum_r;

    wire signed [7:0] a0 = a_vec[7:0],   a1 = a_vec[15:8];
    wire signed [7:0] a2 = a_vec[23:16], a3 = a_vec[31:24];
    wire signed [7:0] a4 = a_vec[39:32], a5 = a_vec[47:40];
    wire signed [7:0] a6 = a_vec[55:48], a7 = a_vec[63:56];

    wire signed [7:0] b0 = b_vec[7:0],   b1 = b_vec[15:8];
    wire signed [7:0] b2 = b_vec[23:16], b3 = b_vec[31:24];
    wire signed [7:0] b4 = b_vec[39:32], b5 = b_vec[47:40];
    wire signed [7:0] b6 = b_vec[55:48], b7 = b_vec[63:56];

    always @(posedge clk) begin
        if (rst) begin
            p0 <= 0; p1 <= 0; p2 <= 0; p3 <= 0;
            p4 <= 0; p5 <= 0; p6 <= 0; p7 <= 0;
            s0 <= 0; s1 <= 0; s2 <= 0; s3 <= 0;
            t0 <= 0; t1 <= 0; sum_r <= 0; acc <= 0;
        end else if (en) begin
            p0 <= a0 * b0; p1 <= a1 * b1;
            p2 <= a2 * b2; p3 <= a3 * b3;
            p4 <= a4 * b4; p5 <= a5 * b5;
            p6 <= a6 * b6; p7 <= a7 * b7;

            s0 <= p0 + p1; s1 <= p2 + p3;
            s2 <= p4 + p5; s3 <= p6 + p7;

            t0 <= s0 + s1; t1 <= s2 + s3;
            sum_r <= t0 + t1;
            acc <= acc + {{13{sum_r[18]}}, sum_r};
        end
    end
endmodule
`default_nettype wire
