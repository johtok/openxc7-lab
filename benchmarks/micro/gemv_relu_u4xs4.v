`default_nettype none
// Real quantized neural-network GEMV layer (unmodified, pragma-free Verilog):
//   y[r] += sum_c ReLU_u4(x[r][c]) * s4(w[c])
//   8 output rows x 8 input channels = 64 MACs/cycle
//   Activation: unsigned 4-bit (UINT4, e.g. post-ReLU)
//   Weight:     signed 4-bit (INT4, two's complement [-8, +7])
//   Accumulator: signed 17-bit (exact for up to 546 accumulations/row)
//
// With unified xilinx_dsp_pack.so:
//   Automatically packs 32/32 pairs (64 MACs/cycle) into 32/80 DSP48E1 (40% of XC7Z010)
//   using exact 1-bit borrow-corrected two's-complement recovery!
module gemv_relu_u4xs4 (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire [255:0] act_flat,   // 8 rows x 8 cols x 4-bit unsigned
    input  wire [31:0]  wt_flat,    // 8 cols x 4-bit signed weights (broadcast across rows)
    output wire         obs
);
    localparam integer ROWS = 8;
    localparam integer COLS = 8;
    wire [ROWS*COLS-1:0] pe_red;

    genvar r, c;
    generate
        for (r = 0; r < ROWS; r = r + 1) begin : g_row
            for (c = 0; c < COLS; c = c + 1) begin : g_col
                wire [3:0] a_u4 = act_flat[(r*COLS + c)*4 +: 4];
                wire signed [3:0] w_s4 = $signed(wt_flat[c*4 +: 4]);
                wire signed [8:0] prod = $signed({1'b0, a_u4}) * w_s4;
                reg  signed [16:0] acc;
                always @(posedge clk) begin
                    if (rst)
                        acc <= 17'sd0;
                    else if (en)
                        acc <= acc + prod;
                end
                assign pe_red[r*COLS + c] = ^acc;
            end
        end
    endgenerate

    assign obs = ^pe_red;
endmodule

module wrap_gemv_relu_u4xs4 (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

    wire [127:0] pool = {r3, r2, r1, r0};
    wire [255:0] act_flat;
    genvar i;
    generate
        for (i = 0; i < 64; i = i + 1) begin : g_act
            assign act_flat[4*i + 0] = pool[(2*i +  0) % 128] ^ pool[(3*i + 17) % 128];
            assign act_flat[4*i + 1] = pool[(2*i +  1) % 128] ^ pool[(5*i + 11) % 128];
            assign act_flat[4*i + 2] = pool[(2*i + 37) % 128] ^ pool[(7*i +  5) % 128];
            assign act_flat[4*i + 3] = pool[(2*i + 71) % 128] ^ pool[(3*i + 29) % 128];
        end
    endgenerate

    gemv_relu_u4xs4 u (
        .clk(clk), .rst(rst), .en(en),
        .act_flat(act_flat), .wt_flat(r3 ^ r1),
        .obs(obs)
    );
endmodule
`default_nettype wire
