`default_nettype none
// Elementary Cellular Automaton Rule 30 Chaotic BIST PRNG (1 LUT3 per bit!).
//   next[i] = q[i+1] ^ (q[i] | q[i-1])   (0 DSP48E1, 0 BRAM, ring boundary)
module ml_ca_rule30_bist #(
    parameter integer W = 32,
    parameter [W-1:0] SEED = 32'h0001_0000
) (
    input  wire         clk, rst, en,
    output reg  [W-1:0] q = SEED
);
    wire [W-1:0] left  = {q[W-2:0], q[W-1]};
    wire [W-1:0] right = {q[0], q[W-1:1]};
    wire [W-1:0] next_q = left ^ (q | right);
    always @(posedge clk) begin
        if (rst) q <= SEED;
        else if (en) q <= next_q;
    end
endmodule
`default_nettype wire
