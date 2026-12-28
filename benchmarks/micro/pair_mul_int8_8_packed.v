`default_nettype none
// Exact 2x-INT8 packed shared-operand multiplication (DSP48E1 25x18).
// For signed a0, a1, b in [-128, 127]:
//   A = (a1 <<< 16) + a0    (exact 25-bit signed!)
//   P = A * b               (exact 33-bit signed!)
//   p_lo = P[15:0] (signed)
//   p_hi = P[31:16] + P[15] (exact signed!)
// Mathematically bit-exact to pair_mul_int8_8 across all inputs.
module packed_2x_int8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0]  a0,
    input  wire signed [7:0]  a1,
    input  wire signed [7:0]  b,
    output reg  signed [15:0] p0,
    output reg  signed [15:0] p1
);
    wire signed [24:0] a_pack = ({{17{a1[7]}}, a1} <<< 16) + {{17{a0[7]}}, a0};
    wire signed [17:0] b_ext  = {{10{b[7]}}, b};
    (* use_dsp = "yes" *) wire signed [42:0] prod = a_pack * b_ext;

    always @(posedge clk) begin
        if (rst) begin
            p0 <= 16'sd0;
            p1 <= 16'sd0;
        end else if (en) begin
            p0 <= prod[15:0];
            p1 <= prod[31:16] + {15'd0, prod[15]};
        end
    end
endmodule

module pair_mul_int8_8_packed (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] a_vec,
    input  wire [31:0] b_vec,
    output reg  signed [31:0] acc
);
    wire signed [15:0] p0, p1, p2, p3, p4, p5, p6, p7;

    packed_2x_int8 u0 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[7:0]),   .a1(a_vec[15:8]),  .b(b_vec[7:0]),   .p0(p0), .p1(p1));
    packed_2x_int8 u1 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[23:16]), .a1(a_vec[31:24]), .b(b_vec[15:8]),  .p0(p2), .p1(p3));
    packed_2x_int8 u2 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[39:32]), .a1(a_vec[47:40]), .b(b_vec[23:16]), .p0(p4), .p1(p5));
    packed_2x_int8 u3 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[55:48]), .a1(a_vec[63:56]), .b(b_vec[31:24]), .p0(p6), .p1(p7));

    reg signed [17:0] s0, s1;
    reg signed [18:0] sum_r;

    always @(posedge clk) begin
        if (rst) begin
            s0 <= 0; s1 <= 0; sum_r <= 0; acc <= 0;
        end else if (en) begin
            s0 <= (p0 + p1) + (p2 + p3);
            s1 <= (p4 + p5) + (p6 + p7);
            sum_r <= s0 + s1;
            acc <= acc + {{13{sum_r[18]}}, sum_r};
        end
    end
endmodule

module wrap_pair_mul_int8_8_packed (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [31:0] r;
    wire signed [31:0] acc;
    lfsr32 u_lfsr (.clk(clk), .rst(rst), .en(en), .q(r));
    pair_mul_int8_8_packed u_dut (
        .clk(clk), .rst(rst), .en(en),
        .a_vec({r, ~r}),
        .b_vec({r[15:0], ~r[31:16]}),
        .acc(acc)
    );
    assign obs = ^acc;
endmodule
`default_nettype wire
