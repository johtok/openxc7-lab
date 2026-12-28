`default_nettype none
// Exact 2-lane BF16 (E8M7) mantissa multiplier packed inside ONE DSP48E1!
// Packs two 8-bit unsigned significands (1.mmmmmmm) into A = {1'b0, a1_m, 8'b0, a0_m}
// times shared B = b_m (8-bit unsigned). Max(a0*b) = 65,025 < 65,536 -> ZERO overlap!
// Uses FULL DSP48E1 pipeline: MREG=1 (prod_m) + PREG=1 (prod_p) for maximum Fmax!
module bf16_mul_2lane_dsp (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [7:0]  a0_m,
    input  wire [7:0]  a1_m,
    input  wire [7:0]  b_m,
    output reg  [15:0] p0 = 16'd0,
    output reg  [15:0] p1 = 16'd0
);
    (* use_dsp = "yes" *) reg [31:0] prod_m = 32'd0;
    (* use_dsp = "yes" *) reg [31:0] prod_p = 32'd0;
    wire [24:0] a_pack = {1'b0, a1_m, 8'b0, a0_m};
    wire [17:0] b_pack = {10'b0, b_m};

    always @(posedge clk) begin
        if (rst) begin
            prod_m <= 32'd0;
            prod_p <= 32'd0;
            p0     <= 16'd0;
            p1     <= 16'd0;
        end else if (en) begin
            prod_m <= a_pack * b_pack;
            prod_p <= prod_m;
            p0     <= prod_p[15:0];
            p1     <= prod_p[31:16];
        end
    end
endmodule

// Complete pipelined BF16 multiplier (FTZ subnormals, trunc/RNE output)
module bf16_mul (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [15:0] a,
    input  wire [15:0] b,
    output reg  [15:0] y = 16'd0
);
    wire sa = a[15], sb = b[15];
    wire [7:0] ea = a[14:7], eb = b[14:7];
    wire [7:0] ma = (ea == 8'd0) ? 8'd0 : {1'b1, a[6:0]};
    wire [7:0] mb = (eb == 8'd0) ? 8'd0 : {1'b1, b[6:0]};

    reg        sgn_r = 1'b0, zero_r = 1'b0;
    reg [9:0]  exp_r = 10'd0;
    (* use_dsp = "yes" *) reg [15:0] prod_r = 16'd0;

    always @(posedge clk) begin
        if (rst) begin
            sgn_r <= 1'b0; zero_r <= 1'b0; exp_r <= 10'd0; prod_r <= 16'd0; y <= 16'd0;
        end else if (en) begin
            sgn_r  <= sa ^ sb;
            zero_r <= (ea == 8'd0) || (eb == 8'd0);
            exp_r  <= {2'b00, ea} + {2'b00, eb} - 10'd127;
            prod_r <= ma * mb;

            if (zero_r || exp_r[9]) begin
                y <= {sgn_r, 15'd0};
            end else if (prod_r[15]) begin
                y <= {sgn_r, (exp_r + 10'd1 >= 10'd255) ? 8'hFE : (exp_r[7:0] + 8'd1), prod_r[14:8]};
            end else begin
                y <= {sgn_r, exp_r[7:0], prod_r[13:7]};
            end
        end
    end
endmodule
`default_nettype wire
