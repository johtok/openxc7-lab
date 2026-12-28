`default_nettype none
// Weight-folded 12,288-MAC/cycle BNN WITH local 8-way x_bits fanout-tree replication!
//   Cuts global x_bits[63:0] fanout from 192x -> 24x per local copy (+512 FFs only!).
//   Explicit LUT6 pop6 primitives (0 CARRY4 in Stage 1) + 3-stage pipeline.
module pop6_lut6 (
    input  wire [5:0] x,
    output wire [2:0] y
);
    LUT6 #(.INIT(64'h6996_9669_9669_6996)) u_b0 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[0]));
    LUT6 #(.INIT(64'h8117_177E_177E_7EE8)) u_b1 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[1]));
    LUT6 #(.INIT(64'hFEE8_E880_E880_8000)) u_b2 (.I0(x[0]), .I1(x[1]), .I2(x[2]), .I3(x[3]), .I4(x[4]), .I5(x[5]), .O(y[2]));
endmodule

module bnn_const_lut_12288_ft (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] x_bits,
    output wire        obs
);
    localparam integer CH = 192;
    localparam integer GROUPS = 8; // 24 channels per replicated x_bits copy!
    wire [CH-1:0] ch_red;

    // Local fanout-tree registers (8 copies x 64 bits = 512 FFs, keep attribute prevents merging)
    (* keep = "true" *) reg [63:0] x_rep [0:GROUPS-1];
    genvar g, c, i;
    generate
        for (g = 0; g < GROUPS; g = g + 1) begin : g_xrep
            always @(posedge clk) begin
                if (rst) x_rep[g] <= 64'd0;
                else if (en) x_rep[g] <= x_bits;
            end
        end

        for (c = 0; c < CH; c = c + 1) begin : g_ch
            localparam [63:0] W = (64'h9E37_79B9_7F4A_7C15 * (c + 1)) ^ 64'hA5A5_5A5A_3C3C_C3C3;
            wire [63:0] xn = ~(x_rep[c / 24] ^ W);

            // Stage 1: 10 x explicit LUT6 pop6 + 1 x 4-bit pop6 -> REGISTERED!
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

module wrap_bnn_const_lut_12288_ft (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    bnn_const_lut_12288_ft u (.clk(clk), .rst(rst), .en(en), .x_bits({r1, r0}), .obs(obs));
endmodule
`default_nettype wire
