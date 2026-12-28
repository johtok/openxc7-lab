`default_nettype none
// #1: Pushed 2-Lane Packed BF16 Mantissa Array (80/80 DSP48E1 = 160 mults/cyc)
// Adds:
//   - Registered a0_r / a1_r / bm_r right before DSP48E1 (breaks LFSR -> DSP launch!)
//   - On-chip MMCME2_BASE (3.0x FCLK0) to sweep finely from 180 -> 300 MHz!
//   - 4-stage pipelined XOR reduction tree (80 -> 16 -> 4 -> 1)
module ebaz_gpio_bf16_mmcm (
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
    wire        mmcm_fb, mmcm_fb_buf, mmcm_out, dsp_clk, mmcm_locked;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));

    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.625),
        .CLKFBOUT_MULT_F(12.0),
        .DIVCLK_DIVIDE(1),
        .CLKOUT0_DIVIDE_F(4.0), // 3.0x FCLK0!
        .STARTUP_WAIT("FALSE")
    ) u_mmcm (
        .CLKIN1(fclk0_buf),
        .CLKFBIN(mmcm_fb_buf),
        .CLKFBOUT(mmcm_fb),
        .CLKOUT0(mmcm_out),
        .LOCKED(mmcm_locked),
        .PWRDWN(1'b0),
        .RST(1'b0)
    );
    BUFG fb_bufg  (.I(mmcm_fb),  .O(mmcm_fb_buf));
    BUFG dsp_bufg (.I(mmcm_out), .O(dsp_clk));

    // 2-FF CDC for rst/start into dsp_clk domain
    wire rst_ext   = gpio_out[2] | ~mmcm_locked;
    wire start_ext = gpio_out[3];
    reg [1:0] rst_s = 2'b11, start_s = 2'b00;
    always @(posedge dsp_clk) begin
        rst_s   <= {rst_s[0], rst_ext};
        start_s <= {start_s[0], start_ext};
    end
    wire rst   = rst_s[1];
    wire start = start_s[1];

    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0, done = 1'b0;
    reg  [23:0] sig = 24'd0;

    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(dsp_clk), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(dsp_clk), .rst(rst), .en(run), .q(r1));
    wire [63:0] pool = {r1, r0};

    localparam integer DSPS = 80;
    wire [DSPS-1:0] dsp_red;
    genvar g;
    generate
        for (g = 0; g < DSPS; g = g + 1) begin : g_dsp
            reg [7:0] a0_r = 8'd0, a1_r = 8'd0, bm_r = 8'd0;
            always @(posedge dsp_clk) begin
                if (rst) begin a0_r <= 8'd0; a1_r <= 8'd0; bm_r <= 8'd0; end
                else if (run) begin
                    a0_r <= {1'b1, pool[(g*3 + 0) % 64 +: 7]};
                    a1_r <= {1'b1, pool[(g*5 + 11) % 64 +: 7]};
                    bm_r <= {1'b1, pool[(g*7 + 23) % 64 +: 7]};
                end
            end
            wire [15:0] p0, p1;
            bf16_mul_2lane_dsp u_d (
                .clk(dsp_clk), .rst(rst), .en(run),
                .a0_m(a0_r), .a1_m(a1_r), .b_m(bm_r),
                .p0(p0), .p1(p1)
            );
            assign dsp_red[g] = (^p0) ^ (^p1);
        end
    endgenerate

    reg [79:0] r_d1 = 80'd0;
    reg [15:0] r_d2 = 16'd0;
    reg [3:0]  r_d3 = 4'd0;
    reg        obs  = 1'b0;
    integer k, j;
    always @(posedge dsp_clk) begin
        if (rst) begin
            r_d1 <= 80'd0; r_d2 <= 16'd0; r_d3 <= 4'd0; obs <= 1'b0;
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else begin
            if (start && !run && !done) begin
                run <= 1'b1; cnt <= 7'd0;
            end else if (run) begin
                r_d1 <= dsp_red;
                for (k = 0; k < 16; k = k + 1) r_d2[k] <= ^r_d1[5*k +: 5];
                for (j = 0; j < 4; j = j + 1)  r_d3[j] <= ^r_d2[4*j +: 4];
                obs <= ^r_d3;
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
    assign gpio_in[29:28] = 2'b10;
    assign gpio_in[30]    = mmcm_locked;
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
