`default_nettype none
// Track A Exp 4 (discovered automatically by egraph_dsp_pack.py!):
// When two signed INT8 products share an operand and are summed:
//   a0*b + a1*b == (a0 + a1) * b
// The (a0 + a1) sum fits natively inside the DSP48E1 pre-adder (D + A)!
// Zero sign-correction, zero unpacking, HALF the DSP48E1 slices, FEWER LUTs than baseline!
module dsp48_factored_2x_int8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0]  a0,
    input  wire signed [7:0]  a1,
    input  wire signed [7:0]  b,
    output wire signed [16:0] sum_p
);
    wire [29:0] a_in = {{22{a0[7]}}, a0};
    wire [24:0] d_in = {{17{a1[7]}}, a1};
    wire [17:0] b_in = {{10{b[7]}}, b};
    wire [47:0] p_out;

    DSP48E1 #(
        .A_INPUT("DIRECT"),
        .B_INPUT("DIRECT"),
        .USE_DPORT("TRUE"),
        .USE_MULT("MULTIPLY"),
        .USE_SIMD("ONE48"),
        .AREG(1), .BREG(1), .DREG(1), .ADREG(1), .MREG(1), .PREG(1),
        .ACASCREG(1), .BCASCREG(1),
        .ALUMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0),
        .CREG(0), .INMODEREG(0), .OPMODEREG(0)
    ) u_dsp (
        .CLK(clk),
        .A(a_in), .B(b_in), .C(48'd0), .D(d_in),
        .ACIN(30'd0), .BCIN(18'd0), .PCIN(48'd0),
        .CARRYIN(1'b0), .CARRYCASCIN(1'b0), .MULTSIGNIN(1'b0), .CARRYINSEL(3'b000),
        .ALUMODE(4'b0000), .INMODE(5'b00100), .OPMODE(7'b0000101),
        .CEA1(1'b0), .CEA2(en), .CEB1(1'b0), .CEB2(en),
        .CED(en), .CEAD(en), .CEM(en), .CEP(en),
        .CEC(1'b0), .CEALUMODE(1'b0), .CECARRYIN(1'b0), .CECTRL(1'b0), .CEINMODE(1'b0),
        .RSTA(rst), .RSTB(rst), .RSTD(rst), .RSTM(rst), .RSTP(rst),
        .RSTC(rst), .RSTALUMODE(rst), .RSTALLCARRYIN(rst), .RSTCTRL(rst), .RSTINMODE(rst),
        .P(p_out),
        .ACOUT(), .BCOUT(), .CARRYCASCOUT(), .CARRYOUT(),
        .MULTSIGNOUT(), .OVERFLOW(), .PATTERNBDETECT(), .PATTERNDETECT(),
        .PCOUT(), .UNDERFLOW()
    );

    assign sum_p = p_out[16:0];
endmodule

module pair_mul_int8_8_factored (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] a_vec,
    input  wire [31:0] b_vec,
    output reg  signed [31:0] acc
);
    wire signed [16:0] s_pair0, s_pair1, s_pair2, s_pair3;

    dsp48_factored_2x_int8 u0 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[7:0]),   .a1(a_vec[15:8]),  .b(b_vec[7:0]),   .sum_p(s_pair0));
    dsp48_factored_2x_int8 u1 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[23:16]), .a1(a_vec[31:24]), .b(b_vec[15:8]),  .sum_p(s_pair1));
    dsp48_factored_2x_int8 u2 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[39:32]), .a1(a_vec[47:40]), .b(b_vec[23:16]), .sum_p(s_pair2));
    dsp48_factored_2x_int8 u3 (.clk(clk), .rst(rst), .en(en), .a0(a_vec[55:48]), .a1(a_vec[63:56]), .b(b_vec[31:24]), .sum_p(s_pair3));

    reg signed [17:0] s0, s1;
    reg signed [18:0] sum_r;

    always @(posedge clk) begin
        if (rst) begin
            s0 <= 0; s1 <= 0; sum_r <= 0; acc <= 0;
        end else if (en) begin
            s0 <= s_pair0 + s_pair1;
            s1 <= s_pair2 + s_pair3;
            sum_r <= s0 + s1;
            acc <= acc + {{13{sum_r[18]}}, sum_r};
        end
    end
endmodule

module wrap_pair_mul_int8_8_factored (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [63:0] a_vec;
    wire [31:0] b_vec;
    wire signed [31:0] acc;
    pair_mul_harness_src u_src (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec));
    pair_mul_int8_8_factored u_dut (.clk(clk), .rst(rst), .en(en), .a_vec(a_vec), .b_vec(b_vec), .acc(acc));
    assign obs = ^acc;
endmodule
`default_nettype wire
