`default_nettype none
module fir_int8_8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0]  x_in,
    input  wire signed [63:0] coeffs,
    output reg  signed [23:0] y_out
);
    reg signed [7:0]  d [0:7];
    reg signed [15:0] p [0:7];
    reg signed [16:0] s0, s1, s2, s3;
    reg signed [17:0] t0, t1;
    integer i;

    wire signed [7:0] c0 = coeffs[7:0],   c1 = coeffs[15:8];
    wire signed [7:0] c2 = coeffs[23:16], c3 = coeffs[31:24];
    wire signed [7:0] c4 = coeffs[39:32], c5 = coeffs[47:40];
    wire signed [7:0] c6 = coeffs[55:48], c7 = coeffs[63:56];

    always @(posedge clk) begin
        if (rst) begin
            for (i = 0; i < 8; i = i + 1) begin
                d[i] <= 8'sd0;
                p[i] <= 16'sd0;
            end
            s0 <= 0; s1 <= 0; s2 <= 0; s3 <= 0;
            t0 <= 0; t1 <= 0; y_out <= 0;
        end else if (en) begin
            d[0] <= x_in;
            for (i = 1; i < 8; i = i + 1)
                d[i] <= d[i - 1];

            p[0] <= d[0] * c0; p[1] <= d[1] * c1;
            p[2] <= d[2] * c2; p[3] <= d[3] * c3;
            p[4] <= d[4] * c4; p[5] <= d[5] * c5;
            p[6] <= d[6] * c6; p[7] <= d[7] * c7;

            s0 <= p[0] + p[1]; s1 <= p[2] + p[3];
            s2 <= p[4] + p[5]; s3 <= p[6] + p[7];

            t0 <= s0 + s1; t1 <= s2 + s3;
            y_out <= {{6{t0[17]}}, t0} + {{6{t1[17]}}, t1};
        end
    end
endmodule
`default_nettype wire
