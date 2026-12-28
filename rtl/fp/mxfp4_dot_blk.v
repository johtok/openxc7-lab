`default_nettype none
// Parameterized MXFP4 (E8M0 shared exponent + B x E2M1) block dot-product!
// Zero barrel shifters inside the MAC tree: sums B exact 9-bit Q4.2 products
// in a pipelined adder tree, applies shared exponent once per block!
module mxfp4_dot_blk #(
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
            fp4_e2m1_mul u_m (.a(a_vec[4*i +: 4]), .b(b_vec[4*i +: 4]), .p_q42(p[i]));
        end
    endgenerate

    // Stage 1: pairwise register (breaks LUT mul -> adder tree!)
    reg signed [9:0] s1 [0:(B/2)-1];
    integer k;
    always @(posedge clk) begin
        if (rst) begin
            for (k = 0; k < B/2; k = k + 1) s1[k] <= 10'sd0;
            sum_q42 <= 16'sd0;
            exp_out <= 10'sd0;
        end else if (en) begin
            for (k = 0; k < B/2; k = k + 1)
                s1[k] <= p[2*k] + p[2*k + 1];
            // Stage 2: reduce registered pairs
            sum_q42 <= 16'sd0;
            begin : b_sum
                reg signed [15:0] acc;
                acc = 16'sd0;
                for (k = 0; k < B/2; k = k + 1)
                    acc = acc + s1[k];
                sum_q42 <= acc;
            end
            // Unbiased shared exponent + Q4.2 shift (-2)
            exp_out <= $signed({2'b00, exp_a}) + $signed({2'b00, exp_b}) - 10'sd256;
        end
    end
endmodule
`default_nettype wire
