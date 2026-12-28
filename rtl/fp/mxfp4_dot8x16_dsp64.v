`default_nettype none
// 8-lane x 16-k MXFP4 dot-product using 64x DSP48E1 (2-in-1 packed SIMD!).
// Each DSP48E1 multiplies (w0 + (w1 << 10)) * x for lane pair (2p, 2p+1),
// where E2M1x2 in [-12, +12], product in [-144, +144] (zero crosstalk in 10-bit lane!).
// Exact 1-bit borrow correction: hi = p[19:10] + p[9], lo = p[9:0].
// Matches mxfp4_dot_blk_lut_p3's EXACT 3-cycle pipeline latency!
module mxfp4_dot8x16_dsp64 (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [511:0]           w_flat,  // 8 lanes x 64-bit
    input  wire [63:0]            x_vec,   // shared 16 x E2M1 activation
    output reg  signed [15:0]     sum0 = 16'sd0,
    output reg  signed [15:0]     sum1 = 16'sd0,
    output reg  signed [15:0]     sum2 = 16'sd0,
    output reg  signed [15:0]     sum3 = 16'sd0,
    output reg  signed [15:0]     sum4 = 16'sd0,
    output reg  signed [15:0]     sum5 = 16'sd0,
    output reg  signed [15:0]     sum6 = 16'sd0,
    output reg  signed [15:0]     sum7 = 16'sd0
);
    function signed [4:0] dec_e2m1_x2;
        input [3:0] c;
        reg signed [4:0] m;
        begin
            case (c[2:0])
                3'd0: m = 5'sd0;
                3'd1: m = 5'sd1;
                3'd2: m = 5'sd2;
                3'd3: m = 5'sd3;
                3'd4: m = 5'sd4;
                3'd5: m = 5'sd6;
                3'd6: m = 5'sd8;
                3'd7: m = 5'sd12;
            endcase
            dec_e2m1_x2 = c[3] ? -m : m;
        end
    endfunction

    // 4 lane pairs x 16 k = 64 DSP48E1 products (registered Stage 1!)
    wire signed [9:0] p_lo [0:3][0:15];
    wire signed [9:0] p_hi [0:3][0:15];
    genvar gp, k;
    generate
        for (gp = 0; gp < 4; gp = gp + 1) begin : g_pair
            for (k = 0; k < 16; k = k + 1) begin : g_k
                wire signed [4:0] w0 = dec_e2m1_x2(w_flat[(2*gp)*64     + 4*k +: 4]);
                wire signed [4:0] w1 = dec_e2m1_x2(w_flat[(2*gp+1)*64   + 4*k +: 4]);
                wire signed [4:0] xv = dec_e2m1_x2(x_vec[4*k +: 4]);
                wire signed [24:0] A = ($signed({{20{w1[4]}}, w1}) <<< 10) + $signed({{20{w0[4]}}, w0});
                wire signed [17:0] B = {{13{xv[4]}}, xv};
                (* use_dsp = "yes" *) reg signed [42:0] P_r = 43'sd0;
                always @(posedge clk) begin
                    if (rst) P_r <= 43'sd0;
                    else if (en) P_r <= A * B;
                end
                assign p_lo[gp][k] = P_r[9:0];
                assign p_hi[gp][k] = $signed(P_r[19:10]) + $signed({9'd0, P_r[9]});
            end
        end
    endgenerate

    // Stage 2: 4x 4-input sums per lane (8 lanes x 4 partial sums)
    reg signed [11:0] s2_lo [0:3][0:3];
    reg signed [11:0] s2_hi [0:3][0:3];
    integer p, q;
    always @(posedge clk) begin
        if (rst) begin
            for (p = 0; p < 4; p = p + 1)
                for (q = 0; q < 4; q = q + 1) begin
                    s2_lo[p][q] <= 12'sd0;
                    s2_hi[p][q] <= 12'sd0;
                end
            sum0 <= 16'sd0; sum1 <= 16'sd0; sum2 <= 16'sd0; sum3 <= 16'sd0;
            sum4 <= 16'sd0; sum5 <= 16'sd0; sum6 <= 16'sd0; sum7 <= 16'sd0;
        end else if (en) begin
            for (p = 0; p < 4; p = p + 1) begin
                for (q = 0; q < 4; q = q + 1) begin
                    s2_lo[p][q] <= ($signed(p_lo[p][4*q]) + $signed(p_lo[p][4*q+1])) +
                                   ($signed(p_lo[p][4*q+2]) + $signed(p_lo[p][4*q+3]));
                    s2_hi[p][q] <= ($signed(p_hi[p][4*q]) + $signed(p_hi[p][4*q+1])) +
                                   ($signed(p_hi[p][4*q+2]) + $signed(p_hi[p][4*q+3]));
                end
            end
            sum0 <= ($signed(s2_lo[0][0]) + $signed(s2_lo[0][1])) + ($signed(s2_lo[0][2]) + $signed(s2_lo[0][3]));
            sum1 <= ($signed(s2_hi[0][0]) + $signed(s2_hi[0][1])) + ($signed(s2_hi[0][2]) + $signed(s2_hi[0][3]));
            sum2 <= ($signed(s2_lo[1][0]) + $signed(s2_lo[1][1])) + ($signed(s2_lo[1][2]) + $signed(s2_lo[1][3]));
            sum3 <= ($signed(s2_hi[1][0]) + $signed(s2_hi[1][1])) + ($signed(s2_hi[1][2]) + $signed(s2_hi[1][3]));
            sum4 <= ($signed(s2_lo[2][0]) + $signed(s2_lo[2][1])) + ($signed(s2_lo[2][2]) + $signed(s2_lo[2][3]));
            sum5 <= ($signed(s2_hi[2][0]) + $signed(s2_hi[2][1])) + ($signed(s2_hi[2][2]) + $signed(s2_hi[2][3]));
            sum6 <= ($signed(s2_lo[3][0]) + $signed(s2_lo[3][1])) + ($signed(s2_lo[3][2]) + $signed(s2_lo[3][3]));
            sum7 <= ($signed(s2_hi[3][0]) + $signed(s2_hi[3][1])) + ($signed(s2_hi[3][2]) + $signed(s2_hi[3][3]));
        end
    end
endmodule
`default_nettype wire
