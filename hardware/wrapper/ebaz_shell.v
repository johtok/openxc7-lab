`default_nettype none
// EBAZ4205 platform shell: preserves the verified Buildroot EMIO Ethernet and
// ZJB05 jumper EMIO UART0 (H16/H17) routes, and attaches the OpenXC7 Lab
// common 0x00-0x24 test register interface to PS7 M_AXI_GP0 (0x4000_0000).
module ebaz_shell #(
    parameter [31:0] DESIGN_ID = 32'hEB42_0001
) (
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
    wire [3:0]  fclk_resetn;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    // AXI3 GP0 wires
    wire        gp0_aresetn;
    wire [11:0] gp0_awid, gp0_arid, gp0_bid, gp0_rid;
    wire [31:0] gp0_awaddr, gp0_araddr, gp0_wdata, gp0_rdata;
    wire [3:0]  gp0_wstrb;
    wire [1:0]  gp0_bresp, gp0_rresp;
    wire        gp0_awvalid, gp0_awready, gp0_wvalid, gp0_wready;
    wire        gp0_bvalid, gp0_bready;
    wire        gp0_arvalid, gp0_arready, gp0_rvalid, gp0_rready, gp0_rlast;

    wire        dut_rst, dut_en;
    wire [31:0] dut_seed_val;
    wire [31:0] dut_result;

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[63:2] = 62'b0;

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
        .MAXIGP0AWID(gp0_awid),
        .MAXIGP0AWADDR(gp0_awaddr),
        .MAXIGP0AWVALID(gp0_awvalid),
        .MAXIGP0AWREADY(gp0_awready),
        .MAXIGP0WDATA(gp0_wdata),
        .MAXIGP0WSTRB(gp0_wstrb),
        .MAXIGP0WVALID(gp0_wvalid),
        .MAXIGP0WREADY(gp0_wready),
        .MAXIGP0BID(gp0_bid),
        .MAXIGP0BRESP(gp0_bresp),
        .MAXIGP0BVALID(gp0_bvalid),
        .MAXIGP0BREADY(gp0_bready),
        .MAXIGP0ARID(gp0_arid),
        .MAXIGP0ARADDR(gp0_araddr),
        .MAXIGP0ARVALID(gp0_arvalid),
        .MAXIGP0ARREADY(gp0_arready),
        .MAXIGP0RID(gp0_rid),
        .MAXIGP0RDATA(gp0_rdata),
        .MAXIGP0RRESP(gp0_rresp),
        .MAXIGP0RLAST(gp0_rlast),
        .MAXIGP0RVALID(gp0_rvalid),
        .MAXIGP0RREADY(gp0_rready),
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

    axil_test_regs #(
        .DESIGN_ID(DESIGN_ID)
    ) u_regs (
        .aclk(fclk0_buf),
        .aresetn(gp0_aresetn & fclk_resetn[0]),
        .s_awid(gp0_awid),
        .s_awaddr(gp0_awaddr),
        .s_awvalid(gp0_awvalid),
        .s_awready(gp0_awready),
        .s_wdata(gp0_wdata),
        .s_wstrb(gp0_wstrb),
        .s_wvalid(gp0_wvalid),
        .s_wready(gp0_wready),
        .s_bid(gp0_bid),
        .s_bresp(gp0_bresp),
        .s_bvalid(gp0_bvalid),
        .s_bready(gp0_bready),
        .s_arid(gp0_arid),
        .s_araddr(gp0_araddr),
        .s_arvalid(gp0_arvalid),
        .s_arready(gp0_arready),
        .s_rid(gp0_rid),
        .s_rdata(gp0_rdata),
        .s_rresp(gp0_rresp),
        .s_rlast(gp0_rlast),
        .s_rvalid(gp0_rvalid),
        .s_rready(gp0_rready),
        .dut_rst(dut_rst),
        .dut_en(dut_en),
        .dut_seed_val(dut_seed_val),
        .dut_result(dut_result)
    );

    // Default plug-in workload: INT8 signed MAC kernel
    mac_int8_1 u_dut (
        .clk(fclk0_buf),
        .rst(dut_rst),
        .en(dut_en),
        .a(dut_seed_val[7:0]),
        .b(dut_seed_val[15:8]),
        .acc(dut_result)
    );
endmodule
`default_nettype wire
