`default_nettype none
// 8-lane x 4-k signed 8-bit BF16-mantissa dot-product using 16x bf16_mul_2lane_dsp!
// Uses ONLY 16 DSP48E1 (MREG=1 + PREG=1 full pipeline!) for 32 MAC/cyc = 64 OP/cyc.
// Total pipeline latency: 4 cycles (prod_m -> prod_p -> p0/p1+sgn -> sum4).
module bfp8_dot4x8_dsp16 (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [255:0]           w_flat,  // 8 lanes x 4 x int8 (32 bits/lane)
    input  wire [31:0]            x_vec,   // shared 4 x int8
    output reg  signed [17:0]     sum0 = 18'sd0,
    output reg  signed [17:0]     sum1 = 18'sd0,
    output reg  signed [17:0]     sum2 = 18'sd0,
    output reg  signed [17:0]     sum3 = 18'sd0,
    output reg  signed [17:0]     sum4 = 18'sd0,
    output reg  signed [17:0]     sum5 = 18'sd0,
    output reg  signed [17:0]     sum6 = 18'sd0,
    output reg  signed [17:0]     sum7 = 18'sd0
);
    function [7:0] abs8;
        input signed [7:0] v;
        begin
            abs8 = v[7] ? (~v + 8'd1) : v;
        end
    endfunction

    wire [15:0] p_lo [0:3][0:3];
    wire [15:0] p_hi [0:3][0:3];
    reg  [3:0]  s_lo_d1 [0:3], s_lo_d2 [0:3], s_lo_d3 [0:3];
    reg  [3:0]  s_hi_d1 [0:3], s_hi_d2 [0:3], s_hi_d3 [0:3];

    genvar gp, k;
    generate
        for (gp = 0; gp < 4; gp = gp + 1) begin : g_pair
            for (k = 0; k < 4; k = k + 1) begin : g_k
                wire signed [7:0] w0 = w_flat[(2*gp)*32   + 8*k +: 8];
                wire signed [7:0] w1 = w_flat[(2*gp+1)*32 + 8*k +: 8];
                wire signed [7:0] xv = x_vec[8*k +: 8];
                bf16_mul_2lane_dsp u_dsp (
                    .clk(clk), .rst(rst), .en(en),
                    .a0_m(abs8(w0)), .a1_m(abs8(w1)), .b_m(abs8(xv)),
                    .p0(p_lo[gp][k]), .p1(p_hi[gp][k])
                );
                always @(posedge clk) begin
                    if (rst) begin
                        s_lo_d1[gp][k] <= 1'b0; s_lo_d2[gp][k] <= 1'b0; s_lo_d3[gp][k] <= 1'b0;
                        s_hi_d1[gp][k] <= 1'b0; s_hi_d2[gp][k] <= 1'b0; s_hi_d3[gp][k] <= 1'b0;
                    end else if (en) begin
                        s_lo_d1[gp][k] <= w0[7] ^ xv[7]; s_lo_d2[gp][k] <= s_lo_d1[gp][k]; s_lo_d3[gp][k] <= s_lo_d2[gp][k];
                        s_hi_d1[gp][k] <= w1[7] ^ xv[7]; s_hi_d2[gp][k] <= s_hi_d1[gp][k]; s_hi_d3[gp][k] <= s_hi_d2[gp][k];
                    end
                end
            end
        end
    endgenerate

    function signed [17:0] sm;
        input sgn;
        input [15:0] mag;
        reg signed [17:0] m;
        begin
            m = {2'b00, mag};
            sm = sgn ? -m : m;
        end
    endfunction

    always @(posedge clk) begin
        if (rst) begin
            sum0 <= 18'sd0; sum1 <= 18'sd0; sum2 <= 18'sd0; sum3 <= 18'sd0;
            sum4 <= 18'sd0; sum5 <= 18'sd0; sum6 <= 18'sd0; sum7 <= 18'sd0;
        end else if (en) begin
            sum0 <= (sm(s_lo_d3[0][0], p_lo[0][0]) + sm(s_lo_d3[0][1], p_lo[0][1])) +
                    (sm(s_lo_d3[0][2], p_lo[0][2]) + sm(s_lo_d3[0][3], p_lo[0][3]));
            sum1 <= (sm(s_hi_d3[0][0], p_hi[0][0]) + sm(s_hi_d3[0][1], p_hi[0][1])) +
                    (sm(s_hi_d3[0][2], p_hi[0][2]) + sm(s_hi_d3[0][3], p_hi[0][3]));
            sum2 <= (sm(s_lo_d3[1][0], p_lo[1][0]) + sm(s_lo_d3[1][1], p_lo[1][1])) +
                    (sm(s_lo_d3[1][2], p_lo[1][2]) + sm(s_lo_d3[1][3], p_lo[1][3]));
            sum3 <= (sm(s_hi_d3[1][0], p_hi[1][0]) + sm(s_hi_d3[1][1], p_hi[1][1])) +
                    (sm(s_hi_d3[1][2], p_hi[1][2]) + sm(s_hi_d3[1][3], p_hi[1][3]));
            sum4 <= (sm(s_lo_d3[2][0], p_lo[2][0]) + sm(s_lo_d3[2][1], p_lo[2][1])) +
                    (sm(s_lo_d3[2][2], p_lo[2][2]) + sm(s_lo_d3[2][3], p_lo[2][3]));
            sum5 <= (sm(s_hi_d3[2][0], p_hi[2][0]) + sm(s_hi_d3[2][1], p_hi[2][1])) +
                    (sm(s_hi_d3[2][2], p_hi[2][2]) + sm(s_hi_d3[2][3], p_hi[2][3]));
            sum6 <= (sm(s_lo_d3[3][0], p_lo[3][0]) + sm(s_lo_d3[3][1], p_lo[3][1])) +
                    (sm(s_lo_d3[3][2], p_lo[3][2]) + sm(s_lo_d3[3][3], p_lo[3][3]));
            sum7 <= (sm(s_hi_d3[3][0], p_hi[3][0]) + sm(s_hi_d3[3][1], p_hi[3][1])) +
                    (sm(s_hi_d3[3][2], p_hi[3][2]) + sm(s_hi_d3[3][3], p_hi[3][3]));
        end
    end
endmodule
`default_nettype wire
