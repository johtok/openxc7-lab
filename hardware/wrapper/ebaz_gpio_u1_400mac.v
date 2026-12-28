`default_nettype none
// Deterministic, bit-exact EMIOGPIO silicon verification shell running our
// unmodified 400-MAC/cycle UINT1 array (sys_u1_400mac_bcast) compiled through
// the unified xilinx_dsp_pack.so pass -> 80/80 DSP48E1 (100% DSP utilization!).
//   Z3- & Bitwuzla-proven layout: 5 lanes x k=5 (A[21:0], A[24]==0, T_max=31).
//   Runs exactly 30 cycles (<= T_max=31) so zero inter-lane overflow occurs!
//
// Register interface via Zynq EMIOGPIO bank 2 (0xE000A048 OUT, 0xE000A068 IN):
//   gpio_out[2]    -> rst  (active high)
//   gpio_out[3]    -> start (run exactly 30 cycles <= T_max 31, then latch)
//   gpio_in[27:4]  <- 24-bit deterministic folding signature of obs
//   gpio_in[30:28] <- 3'b110 magic marker (confirms live bitstream identity)
//   gpio_in[31]    <- done flag (1 when 30-cycle burst completed & latched)
module u1_400mac_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    reg [5:0] count = 6'd0;
    reg       running = 1'b0;
    wire      obs;

    // Unmodified, pragma-free 400-MAC/cycle UINT1 array (auto-packed to 80/80 DSP48E1!)
    wrap_sys_u1_400mac_bcast u_dut (
        .clk(clk),
        .rst(rst),
        .en(running),
        .obs(obs)
    );

    always @(posedge clk) begin
        if (rst) begin
            count   <= 6'd0;
            running <= 1'b0;
            done    <= 1'b0;
            sig     <= 24'd0;
        end else if (start && !running && !done) begin
            running <= 1'b1;
            count   <= 6'd0;
        end else if (running) begin
            sig   <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
            count <= count + 6'd1;
            if (count == 6'd29) begin
                running <= 1'b0;
                done    <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_u1_400mac (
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
    wire [23:0] sig;
    wire        done;

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[27:4]  = sig;
    assign gpio_in[30:28] = 3'b110;
    assign gpio_in[31]    = done;
    assign gpio_in[63:32] = 32'b0;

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

    u1_400mac_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
