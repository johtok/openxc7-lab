`default_nettype none
// Independent uncorrelated 32-bit LFSR bank for pair_mul_int8_8* harnesses
// (prevents -flatten from folding {r, ~r} correlations across the harness).
module pair_mul_harness_src (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    output wire [63:0] a_vec,
    output wire [31:0] b_vec
);
    wire [31:0] r0, r1, r2;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) u_l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) u_l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) u_l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    assign a_vec = {r1, r0};
    assign b_vec = r2;
endmodule
`default_nettype wire
