`default_nettype none
// #3: On-chip MMCME2_BASE clock multiplier feeding u1_400mac_ptree (80/80 DSP48E1)!
// Bridges the 266.67 -> 320.00 MHz IO_PLL integer divider gap finely:
//   With FCLK0 = 100.00 MHz (DIV=16,1): CLKFBOUT_MULT_F = 12.0 -> VCO = 1200 MHz
//   CLKOUT0_DIVIDE_F = 4.0 -> 300.00 MHz!
//   And sweeping FCLK0 (DIV=18,1=88.89MHz -> 266.67 MHz, DIV=17,1=94.12 -> 282.35 MHz,
//   DIV=16,1=100.00 -> 300.00 MHz, DIV=15,1=106.67 -> 320.00 MHz) sweeps the gap finely!
module ebaz_gpio_u1_400mac_mmcm (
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
    wire [23:0] sig;
    wire        done;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));

    MMCME2_BASE #(
        .CLKIN1_PERIOD(10.0),      // nominal 100 MHz input
        .CLKFBOUT_MULT_F(12.0),    // VCO = 1200 MHz @ 100 MHz in (range 600-1200 MHz on -1!)
        .DIVCLK_DIVIDE(1),
        .CLKOUT0_DIVIDE_F(4.0),    // 3x input frequency!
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

    BUFG fb_bufg (.I(mmcm_fb), .O(mmcm_fb_buf));
    BUFG dsp_bufg (.I(mmcm_out), .O(dsp_clk));

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[27:4]  = sig;
    assign gpio_in[29:28] = 2'b11;
    assign gpio_in[30]    = mmcm_locked;
    assign gpio_in[31]    = done;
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

    u1_400mac_ptree_bist u_bist (
        .clk(dsp_clk),
        .rst(gpio_out[2] | ~mmcm_locked),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
