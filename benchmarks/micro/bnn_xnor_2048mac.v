`default_nettype none
// 2,048-MAC/cycle Binary Neural Network (XNOR-popcount) array for XC7Z010CLG400-1!
//   32 parallel output channels x 64 binary inputs/cycle = 2,048 XNOR-MACs/cycle
//   = 4,096 binary ops/cycle!
//   At 100 MHz -> 204.8 GMAC/s (409.6 GOP/s)
//   At 200 MHz -> 409.6 GMAC/s (819.2 GOP/s)
module bnn_xnor_2048mac (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire [63:0]  x_bits,
    input  wire [2047:0] w_bits,
    output wire         obs
);
    localparam integer CH = 32;
    wire [CH-1:0] ch_red;

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            wire [63:0] xn = ~(x_bits ^ w_bits[64*c +: 64]);
            // Balanced 64-bit popcount tree (maps cleanly into LUT6!)
            wire [3:0] s4 [0:15];
            for (i = 0; i < 16; i = i + 1) begin : g_p4
                assign s4[i] = xn[4*i+0] + xn[4*i+1] + xn[4*i+2] + xn[4*i+3];
            end
            wire [4:0] s8 [0:7];
            for (i = 0; i < 8; i = i + 1) begin : g_p8
                assign s8[i] = s4[2*i] + s4[2*i+1];
            end
            wire [5:0] s16 [0:3];
            for (i = 0; i < 4; i = i + 1) begin : g_p16
                assign s16[i] = s8[2*i] + s8[2*i+1];
            end
            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst)
                    acc_r <= 7'd0;
                else if (en)
                    acc_r <= s16[0] + s16[1] + s16[2] + s16[3];
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    assign obs = ^ch_red;
endmodule

module wrap_bnn_xnor_2048mac (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

    wire [127:0] pool = {r3, r2, r1, r0};
    wire [2047:0] w_bits;
    genvar i;
    generate
        for (i = 0; i < 2048; i = i + 1) begin : g_w
            assign w_bits[i] = pool[i % 128] ^ pool[(3*i + 17) % 128];
        end
    endgenerate

    bnn_xnor_2048mac u (
        .clk(clk), .rst(rst), .en(en),
        .x_bits({r1, r0}), .w_bits(w_bits), .obs(obs)
    );
endmodule
`default_nettype wire
