`default_nettype none
// Completely ordinary, unmodified UINT4 output-stationary 8x8 systolic array.
// Zero pragmas, zero DSP48E1 instantiations!
// Tests whether pack_narrow_mac.so automatically transforms real ML hardware
// into 32 DSP48E1 P=P+M slices when flattened before synthesis.
module sys_pe_u4_plain (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [3:0]  a_in,
    input  wire [3:0]  b_in,
    output reg  [3:0]  a_out,
    output reg  [3:0]  b_out,
    output reg  [16:0] acc
);
    always @(posedge clk) begin
        if (rst) begin
            a_out <= 4'd0;
            b_out <= 4'd0;
            acc   <= 17'd0;
        end else if (en) begin
            a_out <= a_in;
            b_out <= b_in;
            acc   <= acc + (a_in * b_in);
        end
    end
endmodule

module sys_u4_8x8_plain (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [31:0] a_vec,
    input  wire [31:0] b_vec,
    output wire        obs
);
    localparam integer ROWS = 8;
    localparam integer COLS = 8;
    wire [3:0] a_w [0:ROWS-1][0:COLS];
    wire [3:0] b_w [0:ROWS][0:COLS-1];
    wire [ROWS*COLS-1:0] red;

    genvar r, c;
    generate
        for (r = 0; r < ROWS; r = r + 1) begin : g_a_in
            assign a_w[r][0] = a_vec[4*r +: 4];
        end
        for (c = 0; c < COLS; c = c + 1) begin : g_b_in
            assign b_w[0][c] = b_vec[4*c +: 4];
        end
        for (r = 0; r < ROWS; r = r + 1) begin : g_row
            for (c = 0; c < COLS; c = c + 1) begin : g_col
                wire [16:0] acc;
                sys_pe_u4_plain u_pe (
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

module wrap_sys_u4_8x8_plain (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    sys_u4_8x8_plain u (.clk(clk), .rst(rst), .en(en), .a_vec(r0), .b_vec(r1), .obs(obs));
endmodule
`default_nettype wire
