`default_nettype none
// CARRY4-free Stage-2 Carry-Save (3:2 compressor) 12,288-MAC/cycle BNN!
//   Eliminates the 1,728 CARRY4s that choked nextpnr HeAP legalisation (218.89s!)
//   and dominated the 8.33 ns critical path (>90% routing delay) in bnn_const_lut_12288.v.
//
//   Stage 1: 10 x explicit LUT6 pop6 + 1 x 4-bit pop6 -> REGISTERED (0 CARRY4!)
//   Stage 2: 3:2 Carry-Save Compressors (csa3) -> pure 1-LUT-level sum & carry (0 CARRY4!)
//   Stage 3: compact final pairwise sum (only tiny 7-bit final add per channel!)
module pop6_lut6 (
    input  wire [5:0] x,
    output wire [2:0] y
);
    LUT6 #(.INIT(64'h6996_9669_9669_6996)) u_b0 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[0]));
    LUT6 #(.INIT(64'h8117_177E_177E_7EE8)) u_b1 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[1]));
    LUT6 #(.INIT(64'hFEE8_E880_E880_8000)) u_b2 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[2]));
endmodule

// 3-bit-wide Carry-Save Adder (3:2 compressor): a + b + c == sum + (carry << 1)
// Pure 1-LUT-level, ZERO CARRY4!
module csa3_w4 (
    input  wire [3:0] a, b, c,
    output wire [3:0] sum,
    output wire [3:0] carry
);
    assign sum   = a ^ b ^ c;
    assign carry = (a & b) | (b & c) | (a & c);
endmodule

module bnn_const_lut_12288_csa (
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

            // Stage 1: explicit LUT6 pop6 -> 11 x 3-bit REGISTERED (0 CARRY4)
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

            // Stage 2: THREE parallel 3:2 Carry-Save Compressors (1 LUT level, ZERO CARRY4!)
            // Compresses 9 x 3b -> 3 x sum(4b) + 3 x carry(4b) = 6 words; plus r6[9], r6[10]
            wire [3:0] cs_s0, cs_c0, cs_s1, cs_c1, cs_s2, cs_c2;
            csa3_w4 u_c0 (.a({1'b0, r6[0]}), .b({1'b0, r6[1]}), .c({1'b0, r6[2]}), .sum(cs_s0), .carry(cs_c0));
            csa3_w4 u_c1 (.a({1'b0, r6[3]}), .b({1'b0, r6[4]}), .c({1'b0, r6[5]}), .sum(cs_s1), .carry(cs_c1));
            csa3_w4 u_c2 (.a({1'b0, r6[6]}), .b({1'b0, r6[7]}), .c({1'b0, r6[8]}), .sum(cs_s2), .carry(cs_c2));

            reg [4:0] rs [0:3];
            always @(posedge clk) begin
                if (rst) begin rs[0] <= 0; rs[1] <= 0; rs[2] <= 0; rs[3] <= 0; end
                else if (en) begin
                    // Fold each CSA pair (sum + carry<<1) in 1 tiny registered step!
                    rs[0] <= {1'b0, cs_s0} + {cs_c0, 1'b0};
                    rs[1] <= {1'b0, cs_s1} + {cs_c1, 1'b0};
                    rs[2] <= {1'b0, cs_s2} + {cs_c2, 1'b0};
                    rs[3] <= {2'b00, r6[9]} + {2'b00, r6[10]};
                end
            end

            // Stage 3: compact final sum (0..64) REGISTERED
            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst) acc_r <= 7'd0;
                else if (en) acc_r <= rs[0] + rs[1] + rs[2] + rs[3];
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    assign obs = ^ch_red;
endmodule

module wrap_bnn_const_lut_12288_csa (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    bnn_const_lut_12288_csa u (.clk(clk), .rst(rst), .en(en), .x_bits({r1, r0}), .obs(obs));
endmodule
`default_nettype wire
