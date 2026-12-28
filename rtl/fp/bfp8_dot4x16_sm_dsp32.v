`default_nettype none
// 16-lane x 4-k sign-magnitude BFP8 dot-product using 32x bf16_mul_2lane_dsp!
// Same 32 DSP48E1 (64 MAC/cyc = 128 OP/cyc) as bfp8_dot8x8_sm_dsp32,
// BUT matches 4-pixel zero-tile skip (z4: 72.6% skipped on MNIST vs 61.3% for z8!).
// Uses exact one's-complement negation trick (zero CARRY4 negations).
// Pipeline latency: 4 cycles (prod_m -> prod_p -> oc+pc -> sum16).
module bfp8_dot4x16_sm_dsp32 (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [511:0]           w_sm,    // 16 lanes x 4 x {sgn, mag[6:0]}
    input  wire [27:0]            x_mag,   // shared 4 x 7-bit magnitude
    input  wire [3:0]             x_sgn,   // shared 4 x 1-bit sign
    output reg  signed [17:0]     sum0  = 18'sd0,
    output reg  signed [17:0]     sum1  = 18'sd0,
    output reg  signed [17:0]     sum2  = 18'sd0,
    output reg  signed [17:0]     sum3  = 18'sd0,
    output reg  signed [17:0]     sum4  = 18'sd0,
    output reg  signed [17:0]     sum5  = 18'sd0,
    output reg  signed [17:0]     sum6  = 18'sd0,
    output reg  signed [17:0]     sum7  = 18'sd0,
    output reg  signed [17:0]     sum8  = 18'sd0,
    output reg  signed [17:0]     sum9  = 18'sd0,
    output reg  signed [17:0]     sum10 = 18'sd0,
    output reg  signed [17:0]     sum11 = 18'sd0,
    output reg  signed [17:0]     sum12 = 18'sd0,
    output reg  signed [17:0]     sum13 = 18'sd0,
    output reg  signed [17:0]     sum14 = 18'sd0,
    output reg  signed [17:0]     sum15 = 18'sd0
);
    function signed [17:0] oc;
        input sgn;
        input [15:0] mag;
        begin
            oc = {{2{sgn}}, (mag ^ {16{sgn}})};
        end
    endfunction

    wire [15:0] p_lo [0:7][0:3];
    wire [15:0] p_hi [0:7][0:3];
    reg  [3:0]  s_lo_d1 [0:7], s_lo_d2 [0:7], s_lo_d3 [0:7];
    reg  [3:0]  s_hi_d1 [0:7], s_hi_d2 [0:7], s_hi_d3 [0:7];

    genvar gp, k;
    generate
        for (gp = 0; gp < 8; gp = gp + 1) begin : g_pair
            for (k = 0; k < 4; k = k + 1) begin : g_k
                wire [7:0] w0 = w_sm[(2*gp)*32   + 8*k +: 8];
                wire [7:0] w1 = w_sm[(2*gp+1)*32 + 8*k +: 8];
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

    wire signed [17:0] lane_s [0:15];
    generate
        for (gp = 0; gp < 8; gp = gp + 1) begin : g_sum
            wire [2:0] pc0 = s_lo_d3[gp][0] + s_lo_d3[gp][1] + s_lo_d3[gp][2] + s_lo_d3[gp][3];
            wire [2:0] pc1 = s_hi_d3[gp][0] + s_hi_d3[gp][1] + s_hi_d3[gp][2] + s_hi_d3[gp][3];
            assign lane_s[2*gp]   = (oc(s_lo_d3[gp][0], p_lo[gp][0]) + oc(s_lo_d3[gp][1], p_lo[gp][1])) +
                                    (oc(s_lo_d3[gp][2], p_lo[gp][2]) + oc(s_lo_d3[gp][3], p_lo[gp][3])) +
                                    $signed({15'd0, pc0});
            assign lane_s[2*gp+1] = (oc(s_hi_d3[gp][0], p_hi[gp][0]) + oc(s_hi_d3[gp][1], p_hi[gp][1])) +
                                    (oc(s_hi_d3[gp][2], p_hi[gp][2]) + oc(s_hi_d3[gp][3], p_hi[gp][3])) +
                                    $signed({15'd0, pc1});
        end
    endgenerate

    always @(posedge clk) begin
        if (rst) begin
            sum0  <= 18'sd0; sum1  <= 18'sd0; sum2  <= 18'sd0; sum3  <= 18'sd0;
            sum4  <= 18'sd0; sum5  <= 18'sd0; sum6  <= 18'sd0; sum7  <= 18'sd0;
            sum8  <= 18'sd0; sum9  <= 18'sd0; sum10 <= 18'sd0; sum11 <= 18'sd0;
            sum12 <= 18'sd0; sum13 <= 18'sd0; sum14 <= 18'sd0; sum15 <= 18'sd0;
        end else if (en) begin
            sum0  <= lane_s[0];  sum1  <= lane_s[1];  sum2  <= lane_s[2];  sum3  <= lane_s[3];
            sum4  <= lane_s[4];  sum5  <= lane_s[5];  sum6  <= lane_s[6];  sum7  <= lane_s[7];
            sum8  <= lane_s[8];  sum9  <= lane_s[9];  sum10 <= lane_s[10]; sum11 <= lane_s[11];
            sum12 <= lane_s[12]; sum13 <= lane_s[13]; sum14 <= lane_s[14]; sum15 <= lane_s[15];
        end
    end
endmodule
`default_nettype wire
