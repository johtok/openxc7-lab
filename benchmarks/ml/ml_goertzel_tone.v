`default_nettype none
// Goertzel Single-Bin DFT Tone Detector (fixed-point Q1.14 coefficient).
// Detects a target frequency bin using only 1 recursive multiply per sample:
//   s[n] = x[n] + coeff * s[n-1] - s[n-2]
//   default COEFF = 2*cos(2*pi/8) = sqrt(2) -> 23170 in Q14 (detects Fs/8!)
module ml_goertzel_tone #(
    parameter signed [15:0] COEFF = 16'sd23170
) (
    input  wire clk, rst, en,
    input  wire signed [11:0] x_in,
    output reg  signed [23:0] s1, s2
);
    wire signed [39:0] prod = COEFF * s1;
    wire signed [23:0] s0 = {{12{x_in[11]}}, x_in} + prod[37:14] - s2;
    always @(posedge clk) begin
        if (rst) begin
            s1 <= 24'sd0;
            s2 <= 24'sd0;
        end else if (en) begin
            s2 <= s1;
            s1 <= s0;
        end
    end
endmodule
`default_nettype wire
