`default_nettype none
// Shared-operand INT8 multiplication baseline: 4 shared activations b[0..3],
// 8 independent weights a[0..7] -> 8 exact signed 16-bit products -> summed.
// Mathematically identical to pair_mul_int8_8_packed.
module pair_mul_int8_8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] a_vec,
    input  wire [31:0] b_vec,
    output reg  signed [31:0] acc
);
    wire signed [7:0] a0 = a_vec[7:0],   a1 = a_vec[15:8];
    wire signed [7:0] a2 = a_vec[23:16], a3 = a_vec[31:24];
    wire signed [7:0] a4 = a_vec[39:32], a5 = a_vec[47:40];
    wire signed [7:0] a6 = a_vec[55:48], a7 = a_vec[63:56];

    wire signed [7:0] b0 = b_vec[7:0],   b1 = b_vec[15:8];
    wire signed [7:0] b2 = b_vec[23:16], b3 = b_vec[31:24];

    reg signed [15:0] p0, p1, p2, p3, p4, p5, p6, p7;
    reg signed [17:0] s0, s1;
    reg signed [18:0] sum_r;

    always @(posedge clk) begin
        if (rst) begin
            p0 <= 0; p1 <= 0; p2 <= 0; p3 <= 0;
            p4 <= 0; p5 <= 0; p6 <= 0; p7 <= 0;
            s0 <= 0; s1 <= 0; sum_r <= 0; acc <= 0;
        end else if (en) begin
            p0 <= a0 * b0; p1 <= a1 * b0;
            p2 <= a2 * b1; p3 <= a3 * b1;
            p4 <= a4 * b2; p5 <= a5 * b2;
            p6 <= a6 * b3; p7 <= a7 * b3;

            s0 <= (p0 + p1) + (p2 + p3);
            s1 <= (p4 + p5) + (p6 + p7);
            sum_r <= s0 + s1;
            acc <= acc + {{13{sum_r[18]}}, sum_r};
        end
    end
endmodule

module wrap_pair_mul_int8_8 (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [63:0] a_vec;
    wire [31:0] b_vec;
    wire signed [31:0] acc;
    pair_mul_harness_src u_src (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec));
    pair_mul_int8_8 u_dut (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec), .acc(acc));
    assign obs = ^acc;
endmodule
`default_nettype wire
