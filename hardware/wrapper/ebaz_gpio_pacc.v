`default_nettype none
// Zero-risk EBAZ4205 silicon validation shell using EMIOGPIO (e000a000.gpio)
// instead of M_AXI_GP0 — eliminates AXI3 bus-hang risk completely!
//   gpio_out[2] -> rst (active high)
//   gpio_out[3] -> en  (active high)
//   gpio_in[4]  <- obs (XOR-folded parity of all 64 UINT4 systolic accumulators)
// Preserves the verified EMIOENET0 (eth0) + EMIOUART0 (H16/H17 -> ttyPS1) routes.
module ebaz_gpio_pacc (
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
    wire        obs;

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]  = 2'b00;
    assign gpio_in[4]    = obs;
    assign gpio_in[63:5] = 59'b0;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));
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

    // 64-PE double-packed UINT4 systolic array (32 DSP48E1, 0 CARRY4, P=P+M)
    wrap_sys_u4_8x8_dsp48_pacc u_ml (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .en(gpio_out[3]),
        .obs(obs)
    );
endmodule
`default_nettype wire
