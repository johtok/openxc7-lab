`default_nettype none
// Track A Exp 2: Explicit DSP48E1 pre-adder (D + A) * B with AREG/BREG/DREG/ADREG/MREG/PREG.
// Absorbs the 25-bit lane-packing adder AND output registers directly inside the DSP48E1!
// Mathematically bit-exact to pair_mul_int8_8 and pair_mul_int8_8_packed.
module dsp48_packed_2x_int8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0]  a0,
    input  wire signed [7:0]  a1,
    input  wire signed [7:0]  b,
    output wire signed [15:0] p0,
    output wire signed [15:0] p1
);
    // A[29:0] carries sign-extended (a1 <<< 16); D[24:0] carries sign-extended a0.
    // Pre-adder computes A + D = (a1 <<< 16) + a0 inside the DSP48E1.
    wire [29:0] a_hi = {{6{a1[7]}}, a1, 16'b0};
    wire [24:0] d_lo = {{17{a0[7]}}, a0};
    wire [17:0] b_in = {{10{b[7]}}, b};
    wire [47:0] p_out;

    DSP48E1 #(
        .A_INPUT("DIRECT"),
        .B_INPUT("DIRECT"),
        .USE_DPORT("TRUE"),
        .USE_MULT("MULTIPLY"),
        .USE_SIMD("ONE48"),
        .AREG(1),
        .BREG(1),
        .DREG(1),
        .ADREG(1),
        .MREG(1),
        .PREG(1),
        .ACASCREG(1),
        .BCASCREG(1),
        .ALUMODEREG(0),
        .CARRYINREG(0),
        .CARRYINSELREG(0),
        .CREG(0),
        .INMODEREG(0),
        .OPMODEREG(0)
    ) u_dsp (
        .CLK(clk),
        .A(a_hi),
        .B(b_in),
        .C(48'd0),
        .D(d_lo),
        .ACIN(30'd0),
        .BCIN(18'd0),
        .PCIN(48'd0),
        .CARRYIN(1'b0),
        .CARRYCASCIN(1'b0),
        .MULTSIGNIN(1'b0),
        .CARRYINSEL(3'b000),
        .ALUMODE(4'b0000),     // Z + X + Y + CIN
        .INMODE(5'b00100),     // (D + A2) * B2
        .OPMODE(7'b0000101),   // Z=0, Y=M, X=M
        .CEA1(1'b0), .CEA2(en),
        .CEB1(1'b0), .CEB2(en),
        .CED(en), .CEAD(en),
        .CEM(en), .CEP(en),
        .CEC(1'b0), .CEALUMODE(1'b0), .CECARRYIN(1'b0), .CECTRL(1'b0), .CEINMODE(1'b0),
        .RSTA(rst), .RSTB(rst), .RSTD(rst),
        .RSTM(rst), .RSTP(rst),
        .RSTC(rst), .RSTALUMODE(rst), .RSTALLCARRYIN(rst), .RSTCTRL(rst), .RSTINMODE(rst),
        .P(p_out),
        .ACOUT(), .BCOUT(), .CARRYCASCOUT(), .CARRYOUT(),
        .MULTSIGNOUT(), .OVERFLOW(), .PATTERNBDETECT(), .PATTERNDETECT(),
        .PCOUT(), .UNDERFLOW()
    );

    assign p0 = p_out[15:0];
    assign p1 = p_out[31:16] + {15'd0, p_out[15]};
endmodule

module pair_mul_int8_8_dsp48 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] a_vec,
    input  wire [31:0] b_vec,
    output reg  signed [31:0] acc
);
    wire signed [15:0] p0, p1, p2, p3, p4, p5, p6, p7;

    dsp48_packed_2x_int8 u0 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[7:0]),   .a1(a_vec[15:8]),  .b(b_vec[7:0]),   .p0(p0), .p1(p1));
    dsp48_packed_2x_int8 u1 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[23:16]), .a1(a_vec[31:24]), .b(b_vec[15:8]),  .p0(p2), .p1(p3));
    dsp48_packed_2x_int8 u2 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[39:32]), .a1(a_vec[47:40]), .b(b_vec[23:16]), .p0(p4), .p1(p5));
    dsp48_packed_2x_int8 u3 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[55:48]), .a1(a_vec[63:56]), .b(b_vec[31:24]), .p0(p6), .p1(p7));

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

module wrap_pair_mul_int8_8_dsp48 (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [31:0] r;
    wire signed [31:0] acc;
    lfsr32 u_lfsr (.clk(clk), .rst(rst), .en(en), .q(r));
    pair_mul_int8_8_dsp48 u_dut (
        .clk(clk), .rst(rst), .en(en),
        .a_vec({r, ~r}),
        .b_vec({r[15:0], ~r[31:16]}),
        .acc(acc)
    );
    assign obs = ^acc;
endmodule
`default_nettype wire
