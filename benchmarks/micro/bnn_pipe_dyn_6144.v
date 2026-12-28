`default_nettype none
// Pipelined dynamic-weight 6,144-MAC/cycle XNOR-BNN (12,288 ops/cycle):
//   Fixes the two bottlenecks of bnn_xnor_6144mac.v (102 MHz, 2.3% FFs):
//     1. Deeply pipelines the 64-bit popcount tree (s4 -> reg -> s16 -> reg -> acc_r)
//     2. Uses LUT6-friendly 3-XNOR/2-bit popcount groupings
module bnn_pipe_dyn_6144 (
    input  wire          clk,
    input  wire          rst,
    input  wire          en,
    input  wire [63:0]   x_bits,
    input  wire [6143:0] w_bits,
    output wire          obs
);
    localparam integer CH = 96;
    wire [CH-1:0] ch_red;

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            wire [63:0] xn = ~(x_bits ^ w_bits[64*c +: 64]);
            // Stage 1: 4-bit popcount (64 bits -> 16 x 3-bit sums) REGISTERED!
            reg [2:0] r4 [0:15];
            for (i = 0; i < 16; i = i + 1) begin : g_s1
                always @(posedge clk) begin
                    if (rst) r4[i] <= 3'd0;
                    else if (en) r4[i] <= xn[4*i+0] + xn[4*i+1] + xn[4*i+2] + xn[4*i+3];
                end
            end
            // Stage 2: 16-bit partial sums (16 -> 4 x 5-bit sums) REGISTERED!
            reg [4:0] r16 [0:3];
            for (i = 0; i < 4; i = i + 1) begin : g_s2
                always @(posedge clk) begin
                    if (rst) r16[i] <= 5'd0;
                    else if (en) r16[i] <= r4[4*i+0] + r4[4*i+1] + r4[4*i+2] + r4[4*i+3];
                end
            end
            // Stage 3: final 64-bit popcount REGISTERED!
            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst) acc_r <= 7'd0;
                else if (en) acc_r <= r16[0] + r16[1] + r16[2] + r16[3];
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    assign obs = ^ch_red;
endmodule

module wrap_bnn_pipe_dyn_6144 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

    wire [127:0] pool = {r3, r2, r1, r0};
    wire [6143:0] w_bits;
    genvar i;
    generate
        for (i = 0; i < 6144; i = i + 1) begin : g_w
            assign w_bits[i] = pool[i % 128] ^ pool[(3*i + 17) % 128];
        end
    endgenerate

    bnn_pipe_dyn_6144 u (.clk(clk), .rst(rst), .en(en), .x_bits({r1, r0}), .w_bits(w_bits), .obs(obs));
endmodule
`default_nettype wire
