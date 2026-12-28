`default_nettype none
// Logarithmic Number System (LNS) Multiplier-Free ML MAC PE (0 DSP48E1!).
// Numbers represented as (sign, zero_flag, exp[3:0]) = (-1)^sign * 2^exp.
// Multiplication becomes pure 4-bit EXPONENT ADDITION + 1 XOR gate!
module ml_lns_mac (
    input  wire       clk, rst, en,
    input  wire       a_sign, a_zero,
    input  wire [3:0] a_exp,
    input  wire       b_sign, b_zero,
    input  wire [3:0] b_exp,
    output reg  signed [23:0] acc
);
    wire       p_zero = a_zero | b_zero;
    wire       p_sign = a_sign ^ b_sign;
    wire [4:0] p_exp  = {1'b0, a_exp} + {1'b0, b_exp}; // pure 4-bit add, 0 DSP48E1!
    wire [23:0] mag   = p_zero ? 24'd0 : (p_exp <= 5'd22 ? (24'd1 << p_exp) : 24'h40_0000);
    wire signed [23:0] prod = p_sign ? -$signed(mag) : $signed(mag);

    always @(posedge clk) begin
        if (rst) acc <= 24'sd0;
        else if (en) acc <= acc + prod;
    end
endmodule
`default_nettype wire
