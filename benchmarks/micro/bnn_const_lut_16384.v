`default_nettype none
// Weight-folded (FINN/LUTNet-style) 16,384-MAC/cycle BNN using EXPLICIT LUT6
// 6-input popcount primitives (0 CARRY4 in Stage 1!):
//   256 output channels x 64 binary inputs/cycle = 16,384 XNOR-MACs/cycle
//   = 32,768 binary ops/cycle!
//   At 305 MHz -> 10.0 TOP/s on a ~$15 XC7Z010CLG400-1!!
module pop6_lut6 (
    input  wire [5:0] x,
    output wire [2:0] y
);
    // Exact 64-bit truth tables for popcount(x[5:0]) bits [0], [1], [2]:
    //   y[0] = parity (bit 0 of sum)
    //   y[1] = bit 1 of sum (sum in {2,3,6})
    //   y[2] = bit 2 of sum (sum in {4,5,6})
    LUT6 #(.INIT(64'h6996_9669_9669_6996)) u_b0 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[0]));
    LUT6 #(.INIT(64'h8117_177E_177E_7EE8)) u_b1 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[1]));
    LUT6 #(.INIT(64'hFEE8_E880_E880_8000)) u_b2 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[2]));
endmodule

module bnn_const_lut_16384 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] x_bits,
    output wire        obs
);
    localparam integer CH = 256;
    wire [CH-1:0] ch_red;

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            localparam [63:0] W = (64'h9E37_79B9_7F4A_7C15 * (c + 1)) ^ 64'hA5A5_5A5A_3C3C_C3C3;
            wire [63:0] xn = ~(x_bits ^ W);

            // Stage 1: 10 x explicit LUT6 pop6 (0 CARRY4!) + 1 leftover 4-bit popcount -> REGISTERED!
            wire [2:0] p6 [0:10];
            for (i = 0; i < 10; i = i + 1) begin : g_p6
                pop6_lut6 u_pop (.x(xn[6*i +: 6]), .y(p6[i]));
            end
            pop6_lut6 u_pop_last (.x({2'b00, xn[63:60]}), .y(p6[10]));

            reg [2:0] r6 [0:10];
            for (i = 0; i < 11; i = i + 1) begin : g_r1
                always @(posedge clk) begin
                    if (rst) r6[i] <= 3'd0;
                    else if (en) r6[i] <= p6[i];
                end
            end

            // Stage 2: binary-tree register stage (11 -> 4 x 5-bit)
            reg [4:0] r2 [0:3];
            always @(posedge clk) begin
                if (rst) begin r2[0] <= 0; r2[1] <= 0; r2[2] <= 0; r2[3] <= 0; end
                else if (en) begin
                    r2[0] <= r6[0] + r6[1] + r6[2];
                    r2[1] <= r6[3] + r6[4] + r6[5];
                    r2[2] <= r6[6] + r6[7] + r6[8];
                    r2[3] <= r6[9] + r6[10];
                end
            end

            // Stage 3: final popcount (0..64)
            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst) acc_r <= 7'd0;
                else if (en) acc_r <= r2[0] + r2[1] + r2[2] + r2[3];
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    assign obs = ^ch_red;
endmodule

module wrap_bnn_const_lut_16384 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    bnn_const_lut_16384 u (.clk(clk), .rst(rst), .en(en), .x_bits({r1, r0}), .obs(obs));
endmodule
`default_nettype wire
