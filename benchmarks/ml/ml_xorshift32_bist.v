`default_nettype none
// Xorshift32 PRNG for High-Quality BIST Stimulus (0 DSP48E1, 0 BRAM!).
// Beats single-tap LFSRs in avalanche & lane decorrelation with minimal LUTs.
module ml_xorshift32_bist #(
    parameter [31:0] SEED = 32'hCAFE_BABE
) (
    input  wire        clk, rst, en,
    output reg  [31:0] q = SEED
);
    wire [31:0] s1 = q  ^ (q  << 13);
    wire [31:0] s2 = s1 ^ (s1 >> 17);
    wire [31:0] s3 = s2 ^ (s2 << 5);
    always @(posedge clk) begin
        if (rst) q <= SEED;
        else if (en) q <= s3;
    end
endmodule
`default_nettype wire
