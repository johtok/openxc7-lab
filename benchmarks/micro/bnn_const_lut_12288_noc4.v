`default_nettype none
// Ultra-fast ZERO-CARRY4-in-Stage1+2 12,288-MAC/cycle BNN for XC7Z010CLG400-1!
//   Every Stage-1 popcount and Stage-2 reduction uses pure LUT6 / 1-LUT-level
//   3:2 carry-save compression (no multi-bit `+` inside Stage 1 or 2 -> eliminates
//   the 1,152 CARRY4s choking nextpnr HeAP strict legalisation!).
module pop6_lut6 (
    input  wire [5:0] x,
    output wire [2:0] y
);
    LUT6 #(.INIT(64'h6996_9669_9669_6996)) u_b0 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[0]));
    LUT6 #(.INIT(64'h8117_177E_177E_7EE8)) u_b1 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[1]));
    LUT6 #(.INIT(64'hFEE8_E880_E880_8000)) u_b2 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[2]));
endmodule

// 1-bit full adder (pure LUT6 pair, 0 CARRY4)
module fa_lut6 (
    input  wire a, b, c,
    output wire s, co
);
    LUT3 #(.INIT(8'h96)) u_s  (.I0(a), .I1(b), .I2(c), .O(s));
    LUT3 #(.INIT(8'hE8)) u_co (.I0(a), .I1(b), .I2(c), .O(co));
endmodule

// 6-bit-weight-aligned reduction: compresses 11 x 3-bit counts (0..64) into a
// single 7-bit popcount in 2 pure-LUT registered stages using ZERO CARRY4!
module bnn_const_lut_12288_noc4 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] x_bits,
    output wire        obs
);
    localparam integer CH = 192;
    wire [CH-1:0] ch_red;

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            localparam [63:0] W = (64'h9E37_79B9_7F4A_7C15 * (c + 1)) ^ 64'hA5A5_5A5A_3C3C_C3C3;
            wire [63:0] xn = ~(x_bits ^ W);

            // Stage 1: 10 x explicit LUT6 pop6 + 1 x 4-bit pop6 -> REGISTERED (0 CARRY4!)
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

            // Stage 2: bit-slice popcount across the 11 words (0..11 ones per bit weight!)
            //   Weight 2^0: 11 bits -> 2x pop6 = two 3-bit counts (0..6, 0..5)
            //   Weight 2^1: 11 bits -> 2x pop6 = two 3-bit counts
            //   Weight 2^2: 11 bits -> 2x pop6 = two 3-bit counts
            //   TOTAL: ZERO CARRY4s in Stage 2! Pure 1-LUT-level depth!
            wire [2:0] w0_a, w0_b, w1_a, w1_b, w2_a, w2_b;
            pop6_lut6 uw0a (.x({r6[5][0], r6[4][0], r6[3][0], r6[2][0], r6[1][0], r6[0][0]}), .y(w0_a));
            pop6_lut6 uw0b (.x({1'b0,     r6[10][0], r6[9][0], r6[8][0], r6[7][0], r6[6][0]}), .y(w0_b));
            pop6_lut6 uw1a (.x({r6[5][1], r6[4][1], r6[3][1], r6[2][1], r6[1][1], r6[0][1]}), .y(w1_a));
            pop6_lut6 uw1b (.x({1'b0,     r6[10][1], r6[9][1], r6[8][1], r6[7][1], r6[6][1]}), .y(w1_b));
            pop6_lut6 uw2a (.x({r6[5][2], r6[4][2], r6[3][2], r6[2][2], r6[1][2], r6[0][2]}), .y(w2_a));
            pop6_lut6 uw2b (.x({1'b0,     r6[10][2], r6[9][2], r6[8][2], r6[7][2], r6[6][2]}), .y(w2_b));

            reg [2:0] rw0a, rw0b, rw1a, rw1b, rw2a, rw2b;
            always @(posedge clk) begin
                if (rst) begin
                    rw0a <= 0; rw0b <= 0; rw1a <= 0; rw1b <= 0; rw2a <= 0; rw2b <= 0;
                end else if (en) begin
                    rw0a <= w0_a; rw0b <= w0_b;
                    rw1a <= w1_a; rw1b <= w1_b;
                    rw2a <= w2_a; rw2b <= w2_b;
                end
            end

            // Stage 3: tiny final weighted sum (6x 3-bit -> 1x 7-bit)
            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst) acc_r <= 7'd0;
                else if (en) acc_r <= ({4'd0, rw0a} + {4'd0, rw0b})
                                    + ({3'd0, rw1a, 1'b0} + {3'd0, rw1b, 1'b0})
                                    + ({2'd0, rw2a, 2'b00} + {2'd0, rw2b, 2'b00});
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    assign obs = ^ch_red;
endmodule

module wrap_bnn_const_lut_12288_noc4 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    bnn_const_lut_12288_noc4 u (.clk(clk), .rst(rst), .en(en), .x_bits({r1, r0}), .obs(obs));
endmodule
`default_nettype wire
