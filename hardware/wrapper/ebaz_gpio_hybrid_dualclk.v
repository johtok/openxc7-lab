`default_nettype none
// Dual-Clock MMCME2_BASE Hybrid Accelerator for XC7Z010CLG400-1!
//   - CLKOUT0 (dsp_clk = 3.0x FCLK0)  -> 80/80 DSP48E1 (400 MAC/cyc, M1P1 + ptree)
//     At FCLK0 = 94.12 MHz (DIV=17,1): VCO = 1129.4 MHz, dsp_clk = 282.35 MHz (225.9 GOP/s!)
//   - CLKOUT1 (bnn_clk = 1.2x FCLK0)  -> 160-ch qclone BNN (10,240 MAC/cyc in LUT6s)
//     At FCLK0 = 94.12 MHz (DIV=17,1): bnn_clk = 112.94 MHz (2.31 TOP/s!)
// Total simultaneous compute on ONE $15 Zynq-7010 die: ~2.54 TOP/s!
module ebaz_gpio_hybrid_dualclk (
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
    wire        mmcm_fb, mmcm_fb_buf, clk0_out, clk1_out, dsp_clk, bnn_clk, mmcm_locked;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));

    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.625),    // ~94.12 MHz nominal
        .CLKFBOUT_MULT_F(12.0),    // VCO = 1129.4 MHz @ 94.12 MHz
        .DIVCLK_DIVIDE(1),
        .CLKOUT0_DIVIDE_F(4.0),    // 3.0x FCLK0 -> 282.35 MHz DSP clock!
        .CLKOUT1_DIVIDE(10),       // 1.2x FCLK0 -> 112.94 MHz BNN clock!
        .STARTUP_WAIT("FALSE")
    ) u_mmcm (
        .CLKIN1(fclk0_buf),
        .CLKFBIN(mmcm_fb_buf),
        .CLKFBOUT(mmcm_fb),
        .CLKOUT0(clk0_out),
        .CLKOUT1(clk1_out),
        .LOCKED(mmcm_locked),
        .PWRDWN(1'b0),
        .RST(1'b0)
    );

    BUFG fb_bufg  (.I(mmcm_fb),  .O(mmcm_fb_buf));
    BUFG dsp_bufg (.I(clk0_out), .O(dsp_clk));
    BUFG bnn_bufg (.I(clk1_out), .O(bnn_clk));

    // Synchronize rst/start into each independent clock domain (2-FF CDC)
    wire rst_ext   = gpio_out[2] | ~mmcm_locked;
    wire start_ext = gpio_out[3];

    reg [1:0] dsp_rst_s = 2'b11, dsp_start_s = 2'b00;
    always @(posedge dsp_clk) begin
        dsp_rst_s   <= {dsp_rst_s[0], rst_ext};
        dsp_start_s <= {dsp_start_s[0], start_ext};
    end

    reg [1:0] bnn_rst_s = 2'b11, bnn_start_s = 2'b00;
    always @(posedge bnn_clk) begin
        bnn_rst_s   <= {bnn_rst_s[0], rst_ext};
        bnn_start_s <= {bnn_start_s[0], start_ext};
    end

    wire [23:0] sig_dsp, sig_bnn;
    wire        done_dsp, done_bnn;

    // Engine A: 80/80 DSP48E1 @ dsp_clk (282.35 MHz!)
    u1_400mac_ptree_bist u_dsp_bist (
        .clk(dsp_clk),
        .rst(dsp_rst_s[1]),
        .start(dsp_start_s[1]),
        .sig(sig_dsp),
        .done(done_dsp)
    );

    // Engine B: 160-ch qclone BNN (10,240 MAC/cyc) @ bnn_clk (112.94 MHz!)
    reg  [6:0] bnn_cnt = 7'd0;
    reg        bnn_run = 1'b0;
    reg        bnn_done_r = 1'b0;
    reg [23:0] bnn_sig_r = 24'd0;
    wire [31:0] br0, br1;
    wire        bnn_obs;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) bl0 (.clk(bnn_clk), .rst(bnn_rst_s[1]), .en(bnn_run), .q(br0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) bl1 (.clk(bnn_clk), .rst(bnn_rst_s[1]), .en(bnn_run), .q(br1));
    bnn_const_lut_10240_qclone u_bnn (
        .clk(bnn_clk), .rst(bnn_rst_s[1]), .en(bnn_run), .x_bits({br1, br0}), .obs(bnn_obs)
    );
    always @(posedge bnn_clk) begin
        if (bnn_rst_s[1]) begin
            bnn_cnt <= 7'd0; bnn_run <= 1'b0; bnn_done_r <= 1'b0; bnn_sig_r <= 24'd0;
        end else if (bnn_start_s[1] && !bnn_run && !bnn_done_r) begin
            bnn_run <= 1'b1; bnn_cnt <= 7'd0;
        end else if (bnn_run) begin
            bnn_sig_r <= {bnn_sig_r[22:0], bnn_sig_r[23] ^ bnn_sig_r[18] ^ bnn_sig_r[12] ^ bnn_sig_r[5] ^ bnn_obs};
            bnn_cnt <= bnn_cnt + 7'd1;
            if (bnn_cnt == 7'd63) begin
                bnn_run <= 1'b0; bnn_done_r <= 1'b1;
            end
        end
    end
    assign sig_bnn  = bnn_sig_r;
    assign done_bnn = bnn_done_r;

    // Combined readback (muxed via gpio_out[4]: 0=DSP sig, 1=BNN sig)
    wire sel_bnn = gpio_out[4];
    assign eth_txd        = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[27:4]  = sel_bnn ? sig_bnn : sig_dsp;
    assign gpio_in[28]    = done_dsp;
    assign gpio_in[29]    = done_bnn;
    assign gpio_in[30]    = mmcm_locked;
    assign gpio_in[31]    = done_dsp & done_bnn;
    assign gpio_in[63:32] = 32'b0;

    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk),
        .MAXIGP0ACLK(fclk0_buf),
        .EMIOUART0RX(uart_rx),
        .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0),
        .EMIOUART0DSRN(1'b1),
        .EMIOUART0DCDN(1'b1),
        .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in),
        .EMIOGPIOO(gpio_out),
        .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk),
        .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),
        .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd),
        .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0),
        .EMIOENET0GMIICOL(1'b0),
        .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOENET0MDIOI(mdio_in),
        .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn)
    );
endmodule
`default_nettype wire
