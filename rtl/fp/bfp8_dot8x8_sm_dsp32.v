`default_nettype none
// 8-lane x 8-k sign-magnitude BFP8 dot-product using 32x bf16_mul_2lane_dsp!
// Tricks for minimal LUT/CARRY4/routing in XC7Z010:
//   1. Pre-encoded {sign[7], mag[6:0]} weights & inputs -> ZERO abs8() hardware!
//   2. One's-complement negation trick:
//        s ? -m : m  ==  {{2{s}}, m ^ {16{s}}} + s
//      Replaces 64x 18-bit negation CARRY4 chains with pure XOR + tiny 3-bit popcount!
//   3. Exact bit-for-bit! Pipeline latency: 5 cycles (prod_m -> prod_p -> p+sgn -> ps -> sum).
module bfp8_dot8x8_sm_dsp32 (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [511:0]           w_sm,    // 8 lanes x 8 x {sgn, mag[6:0]}
    input  wire [55:0]            x_mag,   // shared 8 x 7-bit magnitude
    input  wire [7:0]             x_sgn,   // shared 8 x 1-bit sign
    output reg  signed [18:0]     sum0 = 19'sd0,
    output reg  signed [18:0]     sum1 = 19'sd0,
    output reg  signed [18:0]     sum2 = 19'sd0,
    output reg  signed [18:0]     sum3 = 19'sd0,
    output reg  signed [18:0]     sum4 = 19'sd0,
    output reg  signed [18:0]     sum5 = 19'sd0,
    output reg  signed [18:0]     sum6 = 19'sd0,
    output reg  signed [18:0]     sum7 = 19'sd0
);
    // Pure XOR one's-complement (ZERO CARRY4!)
    function signed [17:0] oc;
        input sgn;
        input [15:0] mag;
        begin
            oc = {{2{sgn}}, (mag ^ {16{sgn}})};
        end
    endfunction

    wire [15:0] p_lo [0:3][0:7];
    wire [15:0] p_hi [0:3][0:7];
    reg  [7:0]  s_lo_d1 [0:3], s_lo_d2 [0:3], s_lo_d3 [0:3];
    reg  [7:0]  s_hi_d1 [0:3], s_hi_d2 [0:3], s_hi_d3 [0:3];

    reg signed [17:0] ps_lo_a [0:3], ps_lo_b [0:3];
    reg signed [17:0] ps_hi_a [0:3], ps_hi_b [0:3];
    reg [3:0]         pc_lo [0:3], pc_hi [0:3];

    genvar gp, k;
    generate
        for (gp = 0; gp < 4; gp = gp + 1) begin : g_pair
            for (k = 0; k < 8; k = k + 1) begin : g_k
                wire [7:0] w0 = w_sm[(2*gp)*64   + 8*k +: 8];
                wire [7:0] w1 = w_sm[(2*gp+1)*64 + 8*k +: 8];
                wire [6:0] xm = x_mag[7*k +: 7];
                wire       xs = x_sgn[k];
                bf16_mul_2lane_dsp u_dsp (
                    .clk(clk), .rst(rst), .en(en),
                    .a0_m({1'b0, w0[6:0]}), .a1_m({1'b0, w1[6:0]}), .b_m({1'b0, xm}),
                    .p0(p_lo[gp][k]), .p1(p_hi[gp][k])
                );
                always @(posedge clk) begin
                    if (rst) begin
                        s_lo_d1[gp][k] <= 1'b0; s_lo_d2[gp][k] <= 1'b0; s_lo_d3[gp][k] <= 1'b0;
                        s_hi_d1[gp][k] <= 1'b0; s_hi_d2[gp][k] <= 1'b0; s_hi_d3[gp][k] <= 1'b0;
                    end else if (en) begin
                        s_lo_d1[gp][k] <= w0[7] ^ xs; s_lo_d2[gp][k] <= s_lo_d1[gp][k]; s_lo_d3[gp][k] <= s_lo_d2[gp][k];
                        s_hi_d1[gp][k] <= w1[7] ^ xs; s_hi_d2[gp][k] <= s_hi_d1[gp][k]; s_hi_d3[gp][k] <= s_hi_d2[gp][k];
                    end
                end
            end
        end
    endgenerate

    integer j;
    always @(posedge clk) begin
        if (rst) begin
            for (j = 0; j < 4; j = j + 1) begin
                ps_lo_a[j] <= 18'sd0; ps_lo_b[j] <= 18'sd0; pc_lo[j] <= 4'd0;
                ps_hi_a[j] <= 18'sd0; ps_hi_b[j] <= 18'sd0; pc_hi[j] <= 4'd0;
            end
            sum0 <= 19'sd0; sum1 <= 19'sd0; sum2 <= 19'sd0; sum3 <= 19'sd0;
            sum4 <= 19'sd0; sum5 <= 19'sd0; sum6 <= 19'sd0; sum7 <= 19'sd0;
        end else if (en) begin
            for (j = 0; j < 4; j = j + 1) begin
                ps_lo_a[j] <= (oc(s_lo_d3[j][0], p_lo[j][0]) + oc(s_lo_d3[j][1], p_lo[j][1])) +
                              (oc(s_lo_d3[j][2], p_lo[j][2]) + oc(s_lo_d3[j][3], p_lo[j][3]));
                ps_lo_b[j] <= (oc(s_lo_d3[j][4], p_lo[j][4]) + oc(s_lo_d3[j][5], p_lo[j][5])) +
                              (oc(s_lo_d3[j][6], p_lo[j][6]) + oc(s_lo_d3[j][7], p_lo[j][7]));
                pc_lo[j]   <= s_lo_d3[j][0] + s_lo_d3[j][1] + s_lo_d3[j][2] + s_lo_d3[j][3] +
                              s_lo_d3[j][4] + s_lo_d3[j][5] + s_lo_d3[j][6] + s_lo_d3[j][7];

                ps_hi_a[j] <= (oc(s_hi_d3[j][0], p_hi[j][0]) + oc(s_hi_d3[j][1], p_hi[j][1])) +
                              (oc(s_hi_d3[j][2], p_hi[j][2]) + oc(s_hi_d3[j][3], p_hi[j][3]));
                ps_hi_b[j] <= (oc(s_hi_d3[j][4], p_hi[j][4]) + oc(s_hi_d3[j][5], p_hi[j][5])) +
                              (oc(s_hi_d3[j][6], p_hi[j][6]) + oc(s_hi_d3[j][7], p_hi[j][7]));
                pc_hi[j]   <= s_hi_d3[j][0] + s_hi_d3[j][1] + s_hi_d3[j][2] + s_hi_d3[j][3] +
                              s_hi_d3[j][4] + s_hi_d3[j][5] + s_hi_d3[j][6] + s_hi_d3[j][7];
            end
            sum0 <= $signed({ps_lo_a[0][17], ps_lo_a[0]}) + $signed({ps_lo_b[0][17], ps_lo_b[0]}) + $signed({15'd0, pc_lo[0]});
            sum1 <= $signed({ps_hi_a[0][17], ps_hi_a[0]}) + $signed({ps_hi_b[0][17], ps_hi_b[0]}) + $signed({15'd0, pc_hi[0]});
            sum2 <= $signed({ps_lo_a[1][17], ps_lo_a[1]}) + $signed({ps_lo_b[1][17], ps_lo_b[1]}) + $signed({15'd0, pc_lo[1]});
            sum3 <= $signed({ps_hi_a[1][17], ps_hi_a[1]}) + $signed({ps_hi_b[1][17], ps_hi_b[1]}) + $signed({15'd0, pc_hi[1]});
            sum4 <= $signed({ps_lo_a[2][17], ps_lo_a[2]}) + $signed({ps_lo_b[2][17], ps_lo_b[2]}) + $signed({15'd0, pc_lo[2]});
            sum5 <= $signed({ps_hi_a[2][17], ps_hi_a[2]}) + $signed({ps_hi_b[2][17], ps_hi_b[2]}) + $signed({15'd0, pc_hi[2]});
            sum6 <= $signed({ps_lo_a[3][17], ps_lo_a[3]}) + $signed({ps_lo_b[3][17], ps_lo_b[3]}) + $signed({15'd0, pc_lo[3]});
            sum7 <= $signed({ps_hi_a[3][17], ps_hi_a[3]}) + $signed({ps_hi_b[3][17], ps_hi_b[3]}) + $signed({15'd0, pc_hi[3]});
        end
    end
endmodule
`default_nettype wire
