`default_nettype none
// Live silicon EMIOGPIO BIST wrapper for our Keyword-Spotting (KWS) 1D-CNN PE
// (`ml_kws_conv1d`: 8-tap INT4 x INT4 + bias + ReLU).
//   gpio_out[2]    -> rst
//   gpio_out[3]    -> start (runs 64 LFSR-fed cycles, folds 24-bit signature)
//   gpio_in[27:4]  <- 24-bit signature
//   gpio_in[30:28] <- 3'b111 magic marker
//   gpio_in[31]    <- done flag
module kws_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    wire [31:0] r0, r1;
    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0;
    wire signed [11:0] y;

    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(run), .q(r1));

    ml_kws_conv1d u_kws (
        .clk(clk), .rst(rst), .en(run),
        .x0($signed(r0[3:0])),   .x1($signed(r0[7:4])),   .x2($signed(r0[11:8])),  .x3($signed(r0[15:12])),
        .x4($signed(r0[19:16])), .x5($signed(r0[23:20])), .x6($signed(r0[27:24])), .x7($signed(r0[31:28])),
        .w0($signed(r1[3:0])),   .w1($signed(r1[7:4])),   .w2($signed(r1[11:8])),  .w3($signed(r1[15:12])),
        .w4($signed(r1[19:16])), .w5($signed(r1[23:20])), .w6($signed(r1[27:24])), .w7($signed(r1[31:28])),
        .bias(12'sd5),
        .y(y)
    );

    always @(posedge clk) begin
        if (rst) begin
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else if (start && !run && !done) begin
            run <= 1'b1; cnt <= 7'd0;
        end else if (run) begin
            sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5]} ^ {12'd0, y};
            cnt <= cnt + 7'd1;
            if (cnt == 7'd63) begin
                run <= 1'b0; done <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_kws (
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
    assign gpio_in[30:28] = 3'b111;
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

    kws_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
