`default_nettype none
// Unmodified, pragma-free 8x8 UINT4 MAC array where adjacent vertical PE pairs
// share the same column operand b_in (the exact layout of broadcast-weight /
// double-row systolic accelerators). Zero DSP48E1 instantiations!
module sys_u4_8x8_bcast (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [31:0] a_vec,
    input  wire [31:0] b_vec,
    output wire        obs
);
    localparam integer PAIR_ROWS = 4;
    localparam integer COLS = 8;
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
                reg [3:0]  a0_r, a1_r, b_r;
                reg [16:0] acc0, acc1;
                always @(posedge clk) begin
                    if (rst) begin
                        a0_r <= 4'd0; a1_r <= 4'd0; b_r <= 4'd0;
                        acc0 <= 17'd0; acc1 <= 17'd0;
                    end else if (en) begin
                        a0_r <= a0_w[r][c];
                        a1_r <= a1_w[r][c];
                        b_r  <= b_w[r][c];
                        acc0 <= acc0 + (a0_w[r][c] * b_w[r][c]);
                        acc1 <= acc1 + (a1_w[r][c] * b_w[r][c]);
                    end
                end
                assign a0_w[r][c+1] = a0_r;
                assign a1_w[r][c+1] = a1_r;
                assign b_w[r+1][c]  = b_r;
                assign red[r*COLS + c] = (^acc0) ^ (^acc1);
            end
        end
    endgenerate
    assign obs = ^red;
endmodule

module wrap_sys_u4_8x8_bcast (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    sys_u4_8x8_bcast u (.clk(clk), .rst(rst), .en(en), .a_vec(r0), .b_vec(r1), .obs(obs));
endmodule
`default_nettype wire
