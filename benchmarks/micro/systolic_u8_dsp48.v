`default_nettype none
// Explicit DSP48E1 (AREG/BREG/MREG/PREG) unsigned 2x-8b packed systolic array.
// Reclaims the fabric prod_r pipeline registers inside the DSP48E1 hard block!
module sys_pe_pair_u8_dsp48 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [7:0]  a0_in,
    input  wire [7:0]  a1_in,
    input  wire [7:0]  b_in,
    output reg  [7:0]  a0_out,
    output reg  [7:0]  a1_out,
    output reg  [7:0]  b_out,
    output reg  [23:0] acc0,
    output reg  [23:0] acc1
);
    wire [29:0] a_in = {6'd0, a1_in, 8'd0, a0_in};
    wire [17:0] b_ext = {10'd0, b_in};
    wire [47:0] p_out;

    DSP48E1 #(
        .A_INPUT("DIRECT"), .B_INPUT("DIRECT"),
        .USE_DPORT("FALSE"), .USE_MULT("MULTIPLY"), .USE_SIMD("ONE48"),
        .AREG(1), .BREG(1), .DREG(0), .ADREG(0), .MREG(1), .PREG(1),
        .ACASCREG(1), .BCASCREG(1),
        .ALUMODEREG(0), .CARRYINREG(0), .CARRYINSELREG(0),
        .CREG(0), .INMODEREG(0), .OPMODEREG(0)
    ) u_dsp (
        .CLK(clk),
        .A(a_in), .B(b_ext), .C(48'd0), .D(25'd0),
        .ACIN(30'd0), .BCIN(18'd0), .PCIN(48'd0),
        .CARRYIN(1'b0), .CARRYCASCIN(1'b0), .MULTSIGNIN(1'b0), .CARRYINSEL(3'b000),
        .ALUMODE(4'b0000), .INMODE(5'b00000), .OPMODE(7'b0000101),
        .CEA1(1'b0), .CEA2(en), .CEB1(1'b0), .CEB2(en),
        .CED(1'b0), .CEAD(1'b0), .CEM(en), .CEP(en),
        .CEC(1'b0), .CEALUMODE(1'b0), .CECARRYIN(1'b0), .CECTRL(1'b0), .CEINMODE(1'b0),
        .RSTA(rst), .RSTB(rst), .RSTD(1'b0), .RSTM(rst), .RSTP(rst),
        .RSTC(rst), .RSTALUMODE(rst), .RSTALLCARRYIN(rst), .RSTCTRL(rst), .RSTINMODE(rst),
        .P(p_out),
        .ACOUT(), .BCOUT(), .CARRYCASCOUT(), .CARRYOUT(),
        .MULTSIGNOUT(), .OVERFLOW(), .PATTERNBDETECT(), .PATTERNDETECT(),
        .PCOUT(), .UNDERFLOW()
    );

    always @(posedge clk) begin
        if (rst) begin
            a0_out <= 8'd0; a1_out <= 8'd0; b_out <= 8'd0;
            acc0 <= 24'd0; acc1 <= 24'd0;
        end else if (en) begin
            a0_out <= a0_in; a1_out <= a1_in; b_out <= b_in;
            acc0   <= acc0 + {8'd0, p_out[15:0]};
            acc1   <= acc1 + {8'd0, p_out[31:16]};
        end
    end
endmodule

module systolic_u8_dsp48 #(
    parameter integer ROWS = 8,
    parameter integer COLS = 8
) (
    input  wire clk,
    input  wire rst,
    input  wire en,
    input  wire [8*ROWS-1:0] a_vec,
    input  wire [8*COLS-1:0] b_vec,
    output wire obs
);
    localparam integer PAIR_ROWS = ROWS / 2;
    wire [7:0] a0_w [0:PAIR_ROWS-1][0:COLS];
    wire [7:0] a1_w [0:PAIR_ROWS-1][0:COLS];
    wire [7:0] b_w  [0:PAIR_ROWS][0:COLS-1];
    wire [PAIR_ROWS*COLS-1:0] red;

    genvar r, c;
    generate
        for (r = 0; r < PAIR_ROWS; r = r + 1) begin : g_a_in
            assign a0_w[r][0] = a_vec[16*r +: 8];
            assign a1_w[r][0] = a_vec[16*r + 8 +: 8];
        end
        for (c = 0; c < COLS; c = c + 1) begin : g_b_in
            assign b_w[0][c] = b_vec[8*c +: 8];
        end
        for (r = 0; r < PAIR_ROWS; r = r + 1) begin : g_row
            for (c = 0; c < COLS; c = c + 1) begin : g_col
                wire [23:0] acc0, acc1;
                sys_pe_pair_u8_dsp48 u_pe (
                    .clk(clk), .rst(rst), .en(en),
                    .a0_in(a0_w[r][c]), .a1_in(a1_w[r][c]), .b_in(b_w[r][c]),
                    .a0_out(a0_w[r][c+1]), .a1_out(a1_w[r][c+1]), .b_out(b_w[r+1][c]),
                    .acc0(acc0), .acc1(acc1)
                );
                assign red[r*COLS + c] = (^acc0) ^ (^acc1);
            end
        end
    endgenerate
    assign obs = ^red;
endmodule

module wrap_sys_u8_8x8_dsp48 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));
    systolic_u8_dsp48 #(.ROWS(8), .COLS(8)) u (.clk(clk), .rst(rst), .en(en), .a_vec({r1, r0}), .b_vec({r3, r2}), .obs(obs));
endmodule
`default_nettype wire
