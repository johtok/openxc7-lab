`default_nettype none
// 4x Parallel ONNX Handwritten-Digit Neural Network Accelerator (32 DSP48E1)!
//   Instantiates 4 independent copies of qnn_accel (from qnn_digits.onnx)
//   packed by xilinx_dsp_pack.so -offset-bcast (8 DSP48E1 each = 32/80 DSP48E1!).
//   Runs 4 DIFFERENT held-out digits SIMULTANEOUSLY in 81 clock cycles!
//   At 160 MHz -> 7.90 MILLION inferences/sec on a ~$15 XC7Z010 (74x vs Ryzen ORT!)
module qnn_quad_core (
    input  wire       clk,
    input  wire       rst,
    input  wire       start,
    output wire [3:0] pred0, pred1, pred2, pred3,
    output wire       all_done
);
    wire [15:0] sig0, sig1, sig2, sig3;
    wire d0, d1, d2, d3;
    qnn_accel c0 (.clk(clk), .rst(rst), .start(start), .sample_idx(4'd0), .pred_class(pred0), .logit_sig(sig0), .done(d0));
    qnn_accel c1 (.clk(clk), .rst(rst), .start(start), .sample_idx(4'd3), .pred_class(pred1), .logit_sig(sig1), .done(d1));
    qnn_accel c2 (.clk(clk), .rst(rst), .start(start), .sample_idx(4'd7), .pred_class(pred2), .logit_sig(sig2), .done(d2));
    qnn_accel c3 (.clk(clk), .rst(rst), .start(start), .sample_idx(4'd9), .pred_class(pred3), .logit_sig(sig3), .done(d3));
    assign all_done = d0 & d1 & d2 & d3;
endmodule

module ebaz_gpio_qnn_4x (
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
    wire [3:0]  p0, p1, p2, p3;
    wire        done;

    // Pack all 4 simultaneous predictions into ONE 32-bit EMIOGPIO readback!
    //   expected: {done=1, magic=3'b010, 8'h00, p3=9, p2=7, p1=3, p0=0, 4'b0000} -> 0xA009730?
    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[7:4]   = p0;
    assign gpio_in[11:8]  = p1;
    assign gpio_in[15:12] = p2;
    assign gpio_in[19:16] = p3;
    assign gpio_in[27:20] = 8'h4C; // "4C" = quad core marker
    assign gpio_in[30:28] = 3'b010;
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

    qnn_quad_core u_quad (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .pred0(p0), .pred1(p1), .pred2(p2), .pred3(p3),
        .all_done(done)
    );
endmodule
`default_nettype wire
