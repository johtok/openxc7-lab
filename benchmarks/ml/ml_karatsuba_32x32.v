`default_nettype none
// Karatsuba Wide 32x32 Unsigned Multiplier:
//   Standard split: 4x (16x16) multiplies
//   Karatsuba:      3x (16x16/17x17) multiplies (-25% DSP48E1!)
module mul32_direct (
    input  wire [31:0] a, b,
    output wire [63:0] p
);
    wire [15:0] a0 = a[15:0], a1 = a[31:16];
    wire [15:0] b0 = b[15:0], b1 = b[31:16];
    wire [31:0] p00 = a0 * b0;
    wire [31:0] p01 = a0 * b1;
    wire [31:0] p10 = a1 * b0;
    wire [31:0] p11 = a1 * b1;
    assign p = {32'd0, p00} + ({16'd0, p01, 16'd0}) + ({16'd0, p10, 16'd0}) + ({p11, 32'd0});
endmodule

module mul32_karatsuba (
    input  wire [31:0] a, b,
    output wire [63:0] p
);
    wire [15:0] a0 = a[15:0], a1 = a[31:16];
    wire [15:0] b0 = b[15:0], b1 = b[31:16];
    wire [16:0] as = {1'b0, a0} + {1'b0, a1};
    wire [16:0] bs = {1'b0, b0} + {1'b0, b1};
    wire [31:0] z0 = a0 * b0;
    wire [31:0] z2 = a1 * b1;
    wire [33:0] z1 = as * bs;
    wire [33:0] mid = z1 - {2'd0, z0} - {2'd0, z2};
    assign p = {32'd0, z0} + ({14'd0, mid, 16'd0}) + ({z2, 32'd0});
endmodule
`default_nettype wire
