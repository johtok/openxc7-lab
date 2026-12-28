`default_nettype none
// Parameterized unsigned 8-bit output-stationary systolic array (XC7Z010-fitting).
// Baseline: 1 DSP48E1 per PE (ROWS * COLS DSPs).
// Packed:   2 adjacent horizontal PEs share b_in -> exact pack2_8u in 1 DSP48E1!
//           (ROWS * (COLS/2) DSPs, ZERO sign correction, Z3 formally proven!)

module sys_pe_u8 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [7:0]  a_in,
    input  wire [7:0]  b_in,
    output reg  [7:0]  a_out,
    output reg  [7:0]  b_out,
    output reg  [23:0] acc
);
    reg [15:0] prod_r;
    always @(posedge clk) begin
        if (rst) begin
            a_out  <= 8'd0;
            b_out  <= 8'd0;
            prod_r <= 16'd0;
            acc    <= 24'd0;
        end else if (en) begin
            a_out  <= a_in;
            b_out  <= b_in;
            prod_r <= a_in * b_in;
            acc    <= acc + {8'd0, prod_r};
        end
    end
endmodule

module sys_pe_pair_u8_packed (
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
    // Exact unsigned 2x-8b packing inside one 25x18 DSP48E1 multiplier (zero correction!)
    wire [24:0] a_pack = {1'b0, a1_in, 8'd0, a0_in};
    wire [17:0] b_ext  = {10'd0, b_in};
    (* use_dsp = "yes" *) wire [42:0] prod = a_pack * b_ext;
    reg [31:0] prod_r;

    always @(posedge clk) begin
        if (rst) begin
            a0_out <= 8'd0;
            a1_out <= 8'd0;
            b_out  <= 8'd0;
            prod_r <= 32'd0;
            acc0   <= 24'd0;
            acc1   <= 24'd0;
        end else if (en) begin
            a0_out <= a0_in;
            a1_out <= a1_in;
            b_out  <= b_in;
            prod_r <= prod[31:0];
            acc0   <= acc0 + {8'd0, prod_r[15:0]};
            acc1   <= acc1 + {8'd0, prod_r[31:16]};
        end
    end
endmodule

module systolic_u8_base #(
    parameter integer ROWS = 4,
    parameter integer COLS = 4
) (
    input  wire clk,
    input  wire rst,
    input  wire en,
    input  wire [8*ROWS-1:0] a_vec,
    input  wire [8*COLS-1:0] b_vec,
    output wire obs
);
    wire [7:0] a_w [0:ROWS-1][0:COLS];
    wire [7:0] b_w [0:ROWS][0:COLS-1];
    wire [ROWS*COLS-1:0] red;

    genvar r, c;
    generate
        for (r = 0; r < ROWS; r = r + 1) begin : g_a_in
            assign a_w[r][0] = a_vec[8*r +: 8];
        end
        for (c = 0; c < COLS; c = c + 1) begin : g_b_in
            assign b_w[0][c] = b_vec[8*c +: 8];
        end
        for (r = 0; r < ROWS; r = r + 1) begin : g_row
            for (c = 0; c < COLS; c = c + 1) begin : g_col
                wire [23:0] acc;
                sys_pe_u8 u_pe (
                    .clk(clk), .rst(rst), .en(en),
                    .a_in(a_w[r][c]), .b_in(b_w[r][c]),
                    .a_out(a_w[r][c+1]), .b_out(b_w[r+1][c]),
                    .acc(acc)
                );
                assign red[r*COLS + c] = ^acc;
            end
        end
    endgenerate
    assign obs = ^red;
endmodule

module systolic_u8_packed #(
    parameter integer ROWS = 4,
    parameter integer COLS = 4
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
                sys_pe_pair_u8_packed u_pe (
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

module wrap_sys_u8_4x4 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    systolic_u8_base #(.ROWS(4), .COLS(4)) u (.clk(clk), .rst(rst), .en(en), .a_vec(r0), .b_vec(r1), .obs(obs));
endmodule

module wrap_sys_u8_4x4_packed (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    systolic_u8_packed #(.ROWS(4), .COLS(4)) u (.clk(clk), .rst(rst), .en(en), .a_vec(r0), .b_vec(r1), .obs(obs));
endmodule

module wrap_sys_u8_8x8 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));
    systolic_u8_base #(.ROWS(8), .COLS(8)) u (.clk(clk), .rst(rst), .en(en), .a_vec({r1, r0}), .b_vec({r3, r2}), .obs(obs));
endmodule

module wrap_sys_u8_8x8_packed (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));
    systolic_u8_packed #(.ROWS(8), .COLS(8)) u (.clk(clk), .rst(rst), .en(en), .a_vec({r1, r0}), .b_vec({r3, r2}), .obs(obs));
endmodule
`default_nettype wire
