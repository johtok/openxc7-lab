`default_nettype none
// Unmodified RTL with shared-operand signed INT8 multiplies summed directly.
// Used to test automatic pre-techmap compiler pass passes/factor_shared_mul.py
// with zero manual DSP48E1 instantiation or pragmas.
module pair_mul_comb_8 (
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

    wire signed [16:0] s0 = (a0 * b0) + (a1 * b0);
    wire signed [16:0] s1 = (a2 * b1) + (a3 * b1);
    wire signed [16:0] s2 = (a4 * b2) + (a5 * b2);
    wire signed [16:0] s3 = (a6 * b3) + (a7 * b3);

    reg signed [16:0] r0, r1, r2, r3;
    reg signed [17:0] t0, t1;
    reg signed [18:0] sum_r;

    always @(posedge clk) begin
        if (rst) begin
            r0 <= 0; r1 <= 0; r2 <= 0; r3 <= 0;
            t0 <= 0; t1 <= 0; sum_r <= 0; acc <= 0;
        end else if (en) begin
            r0 <= s0; r1 <= s1; r2 <= s2; r3 <= s3;
            t0 <= r0 + r1; t1 <= r2 + r3;
            sum_r <= t0 + t1;
            acc <= acc + {{13{sum_r[18]}}, sum_r};
        end
    end
endmodule
`default_nettype wire
