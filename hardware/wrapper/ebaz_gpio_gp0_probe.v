`default_nettype none
// Zero-risk EMIOGPIO diagnostic shell probing PS7 reset/clock signals
// BEFORE attempting any M_AXI_GP0 (0x4000_0000) read!
//   gpio_in[4] <- fclk_resetn[0]
//   gpio_in[5] <- gp0_aresetn
//   gpio_in[6] <- fclk0 heartbeat toggle bit (bit 20 of 21-bit counter -> ~24 Hz @ 50 MHz)
//   gpio_in[7] <- gp0_arvalid (sticky latch: turns 1 if ANY read ever arrives!)
//   gpio_in[30:28] <- 3'b110 magic marker
module ebaz_gpio_gp0_probe (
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
    wire [3:0]  fclk, fclk_resetn;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;
    wire        gp0_aresetn, gp0_arvalid;

    reg [20:0] hb = 21'd0;
    reg        ar_seen = 1'b0;
    always @(posedge fclk0_buf) begin
        hb <= hb + 21'd1;
        if (gp0_arvalid)
            ar_seen <= 1'b1;
    end

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[4]     = fclk_resetn[0];
    assign gpio_in[5]     = gp0_aresetn;
    assign gpio_in[6]     = hb[20];
    assign gpio_in[7]     = ar_seen;
    assign gpio_in[27:8]  = hb[19:0];
    assign gpio_in[30:28] = 3'b110;
    assign gpio_in[31]    = 1'b1;
    assign gpio_in[63:32] = 32'b0;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));
    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk),
        .FCLKRESETN(fclk_resetn),
        .MAXIGP0ACLK(fclk0_buf),
        .MAXIGP0ARESETN(gp0_aresetn),
        .MAXIGP0ARVALID(gp0_arvalid),
        .MAXIGP0ARREADY(1'b0),
        .MAXIGP0AWREADY(1'b0),
        .MAXIGP0WREADY(1'b0),
        .MAXIGP0BVALID(1'b0),
        .MAXIGP0RVALID(1'b0),
        .MAXIGP0RLAST(1'b0),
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
