`default_nettype none
// 8-bit Binary <-> Gray Code 1-Cycle CDC Pointer Encoder/Decoder
// (safe async BRAM FIFO pointer crossing; only 1 bit toggles per increment!).
module ml_gray_cdc (
    input  wire [7:0] bin_in,
    output wire [7:0] gray_out,
    output wire [7:0] bin_roundtrip
);
    assign gray_out = bin_in ^ (bin_in >> 1);
    // Log-depth XOR prefix decode (3 stages for 8-bit!)
    wire [7:0] p1 = gray_out ^ (gray_out >> 4);
    wire [7:0] p2 = p1       ^ (p1       >> 2);
    assign bin_roundtrip = p2 ^ (p2 >> 1);
endmodule
`default_nettype wire
