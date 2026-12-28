`default_nettype none
// Hybrid BF16 (DSP48E1) + MXFP4 (LUT6) Accelerator for XC7Z010CLG400-1!
// Simultaneously uses BOTH fabrics:
//   - 80/80 DSP48E1 (160 2-lane packed BF16 mults/cyc, MREG=1 + 4-stg ptree)
//   - 8 x B=16 MXFP4 dot-product blocks (128 exact E2M1xE2M1 MACs/cyc, 0 DSPs!)
// Total: 160 BF16 mults + 128 MXFP4 MACs per cycle (576 OP/cyc, mixed-precision!)
module ebaz_gpio_bf16_mxfp4_hybrid (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    wire [63:0] gpio_in, gpio_out, gpio_tn;
    wire [3:0]  fclk;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));

    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0, done = 1'b0;
    reg  [23:0] sig = 24'd0;
    wire        rst   = gpio_out[2];
    wire        start = gpio_out[3];

    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(fclk0_buf), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(fclk0_buf), .rst(rst), .en(run), .q(r1));
    wire [63:0]  pool  = {r1, r0};
    wire [127:0] pool2 = {pool, pool};

    // Engine A: 80/80 DSP48E1 (160 BF16 mantissa mults/cyc)
    wire [79:0] dsp_red;
    genvar g;
    generate
        for (g = 0; g < 80; g = g + 1) begin : g_dsp
            wire [15:0] p0, p1;
            wire [7:0] a0 = {1'b1, pool2[(g*3 + 0) % 64 +: 7]};
            wire [7:0] a1 = {1'b1, pool2[(g*5 + 11) % 64 +: 7]};
            wire [7:0] bm = {1'b1, pool2[(g*7 + 23) % 64 +: 7]};
            bf16_mul_2lane_dsp u_d (
                .clk(fclk0_buf), .rst(rst), .en(run),
                .a0_m(a0), .a1_m(a1), .b_m(bm),
                .p0(p0), .p1(p1)
            );
            assign dsp_red[g] = (^p0) ^ (^p1);
        end
    endgenerate

    // Engine B: 8 x B=16 MXFP4 blocks (128 exact E2M1xE2M1 MACs/cyc, 0 DSPs)
    wire [7:0] mx_red;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_mx
            wire signed [15:0] sum_q;
            wire signed [9:0]  exp_o;
            wire [63:0] a_loc = pool2[g +: 64];
            wire [63:0] b_loc = {pool2[(g*3)%64 +: 16], pool2[(g*5)%64 +: 16], pool2[(g*7)%64 +: 16], pool2[(g*11)%64 +: 16]};
            mxfp4_dot_blk #(.B(16)) u_blk (
                .clk(fclk0_buf), .rst(rst), .en(run),
                .exp_a(8'd127 + g[7:0]), .exp_b(8'd129 - g[7:0]),
                .a_vec(a_loc), .b_vec(b_loc),
                .sum_q42(sum_q), .exp_out(exp_o)
            );
            assign mx_red[g] = (^sum_q) ^ (^exp_o);
        end
    endgenerate

    // Pipelined combined reduction
    reg [79:0] r_d1 = 80'd0;
    reg [7:0]  m_d1 = 8'd0;
    reg [15:0] r_d2 = 16'd0;
    reg        m_d2 = 1'b0;
    reg [3:0]  r_d3 = 4'd0;
    reg        obs  = 1'b0;
    integer k, j;
    always @(posedge fclk0_buf) begin
        if (rst) begin
            r_d1 <= 80'd0; m_d1 <= 8'd0; r_d2 <= 16'd0; m_d2 <= 1'b0; r_d3 <= 4'd0; obs <= 1'b0;
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else begin
            if (start && !run && !done) begin
                run <= 1'b1; cnt <= 7'd0;
            end else if (run) begin
                r_d1 <= dsp_red;
                m_d1 <= mx_red;
                for (k = 0; k < 16; k = k + 1) r_d2[k] <= ^r_d1[5*k +: 5];
                m_d2 <= ^m_d1;
                for (j = 0; j < 4; j = j + 1)  r_d3[j] <= ^r_d2[4*j +: 4];
                obs <= (^r_d3) ^ m_d2;
                sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
                cnt <= cnt + 7'd1;
                if (cnt == 7'd63) begin
                    run <= 1'b0; done <= 1'b1;
                end
            end
        end
    end

    assign eth_txd        = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[27:4]  = sig;
    assign gpio_in[30:28] = 3'b100;
    assign gpio_in[31]    = done;
    assign gpio_in[63:32] = 32'd0;

    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk), .MAXIGP0ACLK(fclk0_buf),
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );
endmodule
`default_nettype wire
