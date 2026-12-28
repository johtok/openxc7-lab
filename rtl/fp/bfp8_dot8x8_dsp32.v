`default_nettype none
// 8-lane x 8-k signed 8-bit BF16-mantissa dot-product using 32x bf16_mul_2lane_dsp!
// Uses 32 DSP48E1 (MREG=1 + PREG=1 full pipeline!) for 64 MAC/cyc = 128 OP/cyc.
// Total pipeline latency: 5 cycles (prod_m -> prod_p -> p0/p1+sgn -> pair_sum -> sum8)
// Extra pipeline stage keeps the adder tree short for 123-133 MHz+ closure.
module bfp8_dot8x8_dsp32 (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [511:0]           w_flat,  // 8 lanes x 8 x int8 (64 bits/lane)
    input  wire [63:0]            x_vec,   // shared 8 x int8
    output reg  signed [18:0]     sum0 = 19'sd0,
    output reg  signed [18:0]     sum1 = 19'sd0,
    output reg  signed [18:0]     sum2 = 19'sd0,
    output reg  signed [18:0]     sum3 = 19'sd0,
    output reg  signed [18:0]     sum4 = 19'sd0,
    output reg  signed [18:0]     sum5 = 19'sd0,
    output reg  signed [18:0]     sum6 = 19'sd0,
    output reg  signed [18:0]     sum7 = 19'sd0
);
    function [7:0] abs8;
        input signed [7:0] v;
        begin
            abs8 = v[7] ? (~v + 8'd1) : v;
        end
    endfunction

    function signed [17:0] sm;
        input sgn;
        input [15:0] mag;
        reg signed [17:0] m;
        begin
            m = {2'b00, mag};
            sm = sgn ? -m : m;
        end
    endfunction

    wire [15:0] p_lo [0:3][0:7];
    wire [15:0] p_hi [0:3][0:7];
    reg  [7:0]  s_lo_d1 [0:3], s_lo_d2 [0:3], s_lo_d3 [0:3];
    reg  [7:0]  s_hi_d1 [0:3], s_hi_d2 [0:3], s_hi_d3 [0:3];

    reg signed [17:0] ps_lo_a [0:3], ps_lo_b [0:3];
    reg signed [17:0] ps_hi_a [0:3], ps_hi_b [0:3];

    genvar gp, k;
    generate
        for (gp = 0; gp < 4; gp = gp + 1) begin : g_pair
            for (k = 0; k < 8; k = k + 1) begin : g_k
                wire signed [7:0] w0 = w_flat[(2*gp)*64   + 8*k +: 8];
                wire signed [7:0] w1 = w_flat[(2*gp+1)*64 + 8*k +: 8];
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

    integer j;
    always @(posedge clk) begin
        if (rst) begin
            for (j = 0; j < 4; j = j + 1) begin
                ps_lo_a[j] <= 18'sd0; ps_lo_b[j] <= 18'sd0;
                ps_hi_a[j] <= 18'sd0; ps_hi_b[j] <= 18'sd0;
            end
            sum0 <= 19'sd0; sum1 <= 19'sd0; sum2 <= 19'sd0; sum3 <= 19'sd0;
            sum4 <= 19'sd0; sum5 <= 19'sd0; sum6 <= 19'sd0; sum7 <= 19'sd0;
        end else if (en) begin
            for (j = 0; j < 4; j = j + 1) begin
                ps_lo_a[j] <= (sm(s_lo_d3[j][0], p_lo[j][0]) + sm(s_lo_d3[j][1], p_lo[j][1])) +
                              (sm(s_lo_d3[j][2], p_lo[j][2]) + sm(s_lo_d3[j][3], p_lo[j][3]));
                ps_lo_b[j] <= (sm(s_lo_d3[j][4], p_lo[j][4]) + sm(s_lo_d3[j][5], p_lo[j][5])) +
                              (sm(s_lo_d3[j][6], p_lo[j][6]) + sm(s_lo_d3[j][7], p_lo[j][7]));
                ps_hi_a[j] <= (sm(s_hi_d3[j][0], p_hi[j][0]) + sm(s_hi_d3[j][1], p_hi[j][1])) +
                              (sm(s_hi_d3[j][2], p_hi[j][2]) + sm(s_hi_d3[j][3], p_hi[j][3]));
                ps_hi_b[j] <= (sm(s_hi_d3[j][4], p_hi[j][4]) + sm(s_hi_d3[j][5], p_hi[j][5])) +
                              (sm(s_hi_d3[j][6], p_hi[j][6]) + sm(s_hi_d3[j][7], p_hi[j][7]));
            end
            sum0 <= $signed({ps_lo_a[0][17], ps_lo_a[0]}) + $signed({ps_lo_b[0][17], ps_lo_b[0]});
            sum1 <= $signed({ps_hi_a[0][17], ps_hi_a[0]}) + $signed({ps_hi_b[0][17], ps_hi_b[0]});
            sum2 <= $signed({ps_lo_a[1][17], ps_lo_a[1]}) + $signed({ps_lo_b[1][17], ps_lo_b[1]});
            sum3 <= $signed({ps_hi_a[1][17], ps_hi_a[1]}) + $signed({ps_hi_b[1][17], ps_hi_b[1]});
            sum4 <= $signed({ps_lo_a[2][17], ps_lo_a[2]}) + $signed({ps_lo_b[2][17], ps_lo_b[2]});
            sum5 <= $signed({ps_hi_a[2][17], ps_hi_a[2]}) + $signed({ps_hi_b[2][17], ps_hi_b[2]});
            sum6 <= $signed({ps_lo_a[3][17], ps_lo_a[3]}) + $signed({ps_lo_b[3][17], ps_lo_b[3]});
            sum7 <= $signed({ps_hi_a[3][17], ps_hi_a[3]}) + $signed({ps_hi_b[3][17], ps_hi_b[3]});
        end
    end
endmodule
`default_nettype wire
