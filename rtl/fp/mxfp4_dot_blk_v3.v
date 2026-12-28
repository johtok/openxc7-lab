`default_nettype none
// Parameterized MXFP4 (E8M0 shared exponent + B x E2M1) block dot-product v3
// Applies R_SGN_LATE_NEG + R_MUL_PIPE_REG:
//   - Stage 1: pure 6-input LUT6 magnitude + sign registered (0 MUXF7/MUXF8/CARRY4!)
//   - Stage 2: pairwise signed add with late negation into s1
//   - Stage 3: sum registered pairs into 16-bit sum_q42
// Latency: 3 cycles (exact match to feed_r -> pipe_d1 -> pipe_d2 -> pipe_d3).
module mxfp4_dot_blk_v3 #(
    parameter integer B = 16
) (
    input  wire                   clk,
    input  wire                   rst,
    input  wire                   en,
    input  wire [7:0]             exp_a,
    input  wire [7:0]             exp_b,
    input  wire [4*B-1:0]         a_vec,
    input  wire [4*B-1:0]         b_vec,
    output reg  signed [15:0]     sum_q42 = 16'sd0,
    output reg  signed [9:0]      exp_out = 10'sd0
);
    wire       sgn_w [0:B-1];
    wire [7:0] mag_w [0:B-1];
    genvar i;
    generate
        for (i = 0; i < B; i = i + 1) begin : g_mul
            fp4_e2m1_mul_mag6 u_m (
                .a(a_vec[4*i +: 4]), .b(b_vec[4*i +: 4]),
                .sgn(sgn_w[i]), .mag(mag_w[i])
            );
        end
    endgenerate

    // Stage 1 (R_MUL_PIPE_REG): register 6-input LUT6 mag + sign
    reg       sgn_r [0:B-1];
    reg [7:0] mag_r [0:B-1];
    // Stage 2: pairwise signed sum with late sign negation
    reg signed [9:0] s1 [0:(B/2)-1];

    integer k;
    always @(posedge clk) begin
        if (rst) begin
            for (k = 0; k < B; k = k + 1) begin
                sgn_r[k] <= 1'b0;
                mag_r[k] <= 8'd0;
            end
            for (k = 0; k < B/2; k = k + 1) s1[k] <= 10'sd0;
            sum_q42 <= 16'sd0;
            exp_out <= 10'sd0;
        end else if (en) begin
            for (k = 0; k < B; k = k + 1) begin
                sgn_r[k] <= sgn_w[k];
                mag_r[k] <= mag_w[k];
            end
            for (k = 0; k < B/2; k = k + 1) begin : b_pair
                reg signed [9:0] p0, p1;
                p0 = sgn_r[2*k]   ? -$signed({2'b00, mag_r[2*k]})   : $signed({2'b00, mag_r[2*k]});
                p1 = sgn_r[2*k+1] ? -$signed({2'b00, mag_r[2*k+1]}) : $signed({2'b00, mag_r[2*k+1]});
                s1[k] <= p0 + p1;
            end
            begin : b_sum
                reg signed [15:0] acc;
                acc = 16'sd0;
                for (k = 0; k < B/2; k = k + 1)
                    acc = acc + s1[k];
                sum_q42 <= acc;
            end
            exp_out <= $signed({2'b00, exp_a}) + $signed({2'b00, exp_b}) - 10'sd256;
        end
    end
endmodule
`default_nettype wire
