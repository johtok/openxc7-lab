`default_nettype none
// Branchless Signed ABS (0 muxes!) + 1-Bit Signed Overflow Detector
// (exact cout ^ cin_msb — 1 single LUT2!).
module ml_branchless_alu (
    input  wire signed [7:0] x, a, b,
    output wire [7:0]        abs_x,
    output wire signed [7:0] sum_ab,
    output wire              ovf_ab
);
    wire [7:0] mask = {8{x[7]}};
    assign abs_x = (x ^ mask) - mask;

    assign sum_ab = a + b;
    // Exact signed overflow: inputs share sign AND output sign flips
    assign ovf_ab = (~(a[7] ^ b[7])) & (a[7] ^ sum_ab[7]);
endmodule
`default_nettype wire
