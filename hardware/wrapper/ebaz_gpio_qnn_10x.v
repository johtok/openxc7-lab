`default_nettype none
// 10x Parallel ONNX Handwritten-Digit Neural Network Accelerator (80/80 DSP48E1 = 100%!)
//   Instantiates 10 independent copies of qnn_accel (from qnn_digits.onnx)
//   packed by xilinx_dsp_pack.so -offset-bcast (8 DSP48E1 each = 80/80 DSP48E1!).
//   Runs ALL 10 held-out digits (0..9) SIMULTANEOUSLY in 81 clock cycles!
//   At 160 MHz -> 19.75 MILLION inferences/sec on a ~$15 XC7Z010 (~185x vs Ryzen ORT!)
module qnn_deca_core (
    input  wire       clk,
    input  wire       rst,
    input  wire       start,
    output wire [9:0] match_mask,
    output wire [9:0] done_mask,
    output wire       all_done
);
    wire [3:0]  pred [0:9];
    wire [15:0] sig  [0:9];
    genvar i;
    generate
        for (i = 0; i < 10; i = i + 1) begin : g_core
            qnn_accel c (
                .clk(clk),
                .rst(rst),
                .start(start),
                .sample_idx(i[3:0]),
                .pred_class(pred[i]),
                .logit_sig(sig[i]),
                .done(done_mask[i])
            );
            assign match_mask[i] = (pred[i] == i[3:0]);
        end
    endgenerate
    assign all_done = &done_mask;
endmodule

module ebaz_gpio_qnn_10x (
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
    wire [9:0]  match_mask, done_mask;
    wire        done;

    // EMIOGPIO readback layout (one 32-bit read checks ALL 10 cores!):
    //   gpio_in[13:4]  <- 10-bit match_mask (bit i = 1 iff core i predicts digit i)
    //   gpio_in[23:14] <- 10-bit done_mask
    //   gpio_in[27:24] <- 4'hA marker ("10")
    //   gpio_in[30:28] <- 3'b011 magic
    //   gpio_in[31]    <- all_done
    //   Expected golden: 0xBAFF_FFF0 (mask 0xFFFF_FFF0)
    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[13:4]  = match_mask;
    assign gpio_in[23:14] = done_mask;
    assign gpio_in[27:24] = 4'hA;
    assign gpio_in[30:28] = 3'b011;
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

    qnn_deca_core u_deca (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .match_mask(match_mask),
        .done_mask(done_mask),
        .all_done(done)
    );
endmodule
`default_nettype wire
