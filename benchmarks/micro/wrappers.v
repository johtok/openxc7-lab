`default_nettype none
// Independent parameterized LFSR so multi-lane DUT inputs are uncorrelated
// (prevents -flatten from folding {r, ~r} harness correlations into the DUT).
module lfsr32 #(
    parameter [31:0] SEED = 32'hACE1_BEEF,
    parameter [31:0] POLY = 32'h8020_0003
) (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    output reg  [31:0] q
);
    wire fb = ^(q & POLY);
    always @(posedge clk) begin
        if (rst)
            q <= SEED;
        else if (en)
            q <= {q[30:0], fb};
    end
endmodule

module wrap_mac_int8_1 (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [31:0] r0;
    wire signed [31:0] acc;
    lfsr32 #(.SEED(32'hACE1_BEEF), .POLY(32'h8020_0003)) u_l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    mac_int8_1 u_dut (
        .clk(clk), .rst(rst), .en(en),
        .a(r0[7:0]), .b(r0[15:8]), .acc(acc)
    );
    assign obs = ^acc;
endmodule

module wrap_dot_int8_8 (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [31:0] r0, r1, r2, r3;
    wire signed [31:0] acc;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) u_l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) u_l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) u_l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) u_l3 (.clk(clk), .rst(rst), .en(en), .q(r3));
    dot_int8_8 u_dut (
        .clk(clk), .rst(rst), .en(en),
        .a_vec({r1, r0}),
        .b_vec({r3, r2}),
        .acc(acc)
    );
    assign obs = ^acc;
endmodule

module wrap_fir_int8_8 (
    input  wire clk,
    input  wire rst,
    input  wire en,
    output wire obs
);
    wire [31:0] r0, r1, r2;
    wire signed [23:0] y_out;
    lfsr32 #(.SEED(32'h1122_3344), .POLY(32'h8020_0003)) u_l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h5566_7788), .POLY(32'h8000_0057)) u_l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'h99AA_BBCC), .POLY(32'h8000_0062)) u_l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    fir_int8_8 u_dut (
        .clk(clk), .rst(rst), .en(en),
        .x_in(r0[7:0]),
        .coeffs({r2, r1}),
        .y_out(y_out)
    );
    assign obs = ^y_out;
endmodule
`default_nettype wire
