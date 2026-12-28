`default_nettype none
// Minimal combinational M_AXI_GP0 responder (no clock/reset needed) to isolate
// PS7/SLCR/prjxray GP0 connectivity from FCLK0/axil_test_regs.
module ebaz_shell_comb (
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
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;
    wire [11:0] gp0_arid;
    wire        gp0_arvalid;

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[63:2] = 62'b0;

    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk),
        .MAXIGP0ACLK(eth_rxclk),
        .MAXIGP0ARID(gp0_arid),
        .MAXIGP0ARVALID(gp0_arvalid),
        .MAXIGP0ARREADY(1'b1),
        .MAXIGP0RID(gp0_arid),
        .MAXIGP0RDATA(32'hEB42_BEEF),
        .MAXIGP0RRESP(2'b00),
        .MAXIGP0RLAST(1'b1),
        .MAXIGP0RVALID(1'b1),
        .MAXIGP0AWREADY(1'b1),
        .MAXIGP0WREADY(1'b1),
        .MAXIGP0BVALID(1'b0),
        .MAXIGP0BRESP(2'b00),
        .MAXIGP0BID(12'd0),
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
