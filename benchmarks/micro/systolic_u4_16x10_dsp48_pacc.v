`default_nettype none
// Full XC7Z010 stress test: 100% DSP48E1 utilization (80/80 DSPs)!
// 8 pair-rows (= 16 logical rows) x 10 cols = 160 logical UINT4 MACs/cycle!
//   At 100 MHz -> 16 GMAC/s (32 GOP/s)
//   At 200 MHz -> 32 GMAC/s (64 GOP/s)
// Exact for up to 582 consecutive accumulations per lane (P = P + M inside DSP48E1).
module systolic_u4_16x10_dsp48_pacc (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] a_vec,
    input  wire [39:0] b_vec,
    output wire        obs
);
    localparam integer PAIR_ROWS = 8;
    localparam integer COLS = 10;
    wire [3:0] a0_w [0:PAIR_ROWS-1][0:COLS];
    wire [3:0] a1_w [0:PAIR_ROWS-1][0:COLS];
    wire [3:0] b_w  [0:PAIR_ROWS][0:COLS-1];
    wire [PAIR_ROWS*COLS-1:0] red;

    genvar r, c;
    generate
        for (r = 0; r < PAIR_ROWS; r = r + 1) begin : g_a_in
            assign a0_w[r][0] = a_vec[8*r +: 4];
            assign a1_w[r][0] = a_vec[8*r + 4 +: 4];
        end
        for (c = 0; c < COLS; c = c + 1) begin : g_b_in
            assign b_w[0][c] = b_vec[4*c +: 4];
        end
        for (r = 0; r < PAIR_ROWS; r = r + 1) begin : g_row
            for (c = 0; c < COLS; c = c + 1) begin : g_col
                wire [16:0] acc0, acc1;
                sys_pe_pair_u4_dsp48_pacc u_pe (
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

module wrap_sys_u4_16x10_dsp48_pacc (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));
    systolic_u4_16x10_dsp48_pacc u (.clk(clk), .rst(rst), .en(en), .a_vec({r1, r0}), .b_vec({r3[7:0], r2}), .obs(obs));
endmodule
`default_nettype wire
