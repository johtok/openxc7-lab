`default_nettype none
// Rank #5 (EXACT): 3-Lane Unsigned 4-bit Packing Inside ONE DSP48E1!
// Packs THREE independent 4-bit activations into A[24:0]:
//   A = {1'b0, a2[3:0], 4'b0, a1[3:0], 4'b0, a0[3:0]}  (20 bits used <= 24!)
// times shared 4-bit weight B = b[3:0].
// Max(a_i * b) = 15 * 15 = 225 < 256 = 2^8 -> ZERO carry overlap!
// Triples 80 DSP48E1s -> 240 exact 4x4 multiplies/cycle on XC7Z010!
module int4_3lane_dsp (
    input  wire       clk,
    input  wire       rst,
    input  wire       en,
    input  wire [3:0] a0, a1, a2, b,
    output reg  [7:0] p0 = 8'd0, p1 = 8'd0, p2 = 8'd0
);
    (* use_dsp = "yes" *) reg [23:0] prod_m = 24'd0;
    (* use_dsp = "yes" *) reg [23:0] prod_p = 24'd0;
    wire [24:0] a_pack = {5'b0, a2, 4'b0, a1, 4'b0, a0};
    wire [17:0] b_pack = {14'b0, b};

    always @(posedge clk) begin
        if (rst) begin
            prod_m <= 24'd0; prod_p <= 24'd0;
            p0 <= 8'd0; p1 <= 8'd0; p2 <= 8'd0;
        end else if (en) begin
            prod_m <= a_pack * b_pack;
            prod_p <= prod_m;
            p0     <= prod_p[7:0];
            p1     <= prod_p[15:8];
            p2     <= prod_p[23:16];
        end
    end
endmodule
`default_nettype wire
