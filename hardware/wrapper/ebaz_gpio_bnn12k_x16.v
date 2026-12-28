`default_nettype none
// 16x-cloned 12,288-MAC/cycle BNN for XC7Z010CLG400-1!
// 2-level fanout tree for x_bits: 1 -> 4 -> 16 (* keep = "true" *) registers
// (12 channels per leaf clone) + pipelined 3-stage channel XOR reduction tree.
module bnn_const_lut_12288_x16 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] x_bits,
    output reg         obs = 1'b0
);
    localparam integer CH = 192;
    wire [CH-1:0] ch_red;

    // Level 1: 4 quadrant copies (fanout 4 from LFSR)
    (* keep = "true" *) reg [63:0] xm0 = 64'd0, xm1 = 64'd0, xm2 = 64'd0, xm3 = 64'd0;
    // Level 2: 16 local copies (12 channels each!)
    (* keep = "true" *) reg [63:0] xl [0:15];
    integer q;
    always @(posedge clk) begin
        if (rst) begin
            xm0 <= 64'd0; xm1 <= 64'd0; xm2 <= 64'd0; xm3 <= 64'd0;
            for (q = 0; q < 16; q = q + 1) xl[q] <= 64'd0;
        end else if (en) begin
            xm0 <= x_bits; xm1 <= x_bits; xm2 <= x_bits; xm3 <= x_bits;
            for (q = 0; q < 4; q = q + 1) begin
                xl[q]    <= xm0;
                xl[q+4]  <= xm1;
                xl[q+8]  <= xm2;
                xl[q+12] <= xm3;
            end
        end
    end

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            localparam [63:0] W = (64'h9E37_79B9_7F4A_7C15 * (c + 1)) ^ 64'hA5A5_5A5A_3C3C_C3C3;
            wire [63:0] x_loc = xl[c / 12];
            wire [63:0] xn = ~(x_loc ^ W);

            wire [2:0] p6 [0:10];
            for (i = 0; i < 10; i = i + 1) begin : g_p6
                pop6_lut6 u_pop (.x(xn[6*i +: 6]), .y(p6[i]));
            end
            pop6_lut6 u_pop_last (.x({2'b00, xn[63:60]}), .y(p6[10]));

            reg [2:0] r6 [0:10];
            for (i = 0; i < 11; i = i + 1) begin : g_r1
                always @(posedge clk) begin
                    if (rst) r6[i] <= 3'd0;
                    else if (en) r6[i] <= p6[i];
                end
            end

            wire [2:0] w0_a, w0_b, w1_a, w1_b, w2_a, w2_b;
            pop6_lut6 uw0a (.x({r6[5][0], r6[4][0], r6[3][0], r6[2][0], r6[1][0], r6[0][0]}), .y(w0_a));
            pop6_lut6 uw0b (.x({1'b0,     r6[10][0], r6[9][0], r6[8][0], r6[7][0], r6[6][0]}), .y(w0_b));
            pop6_lut6 uw1a (.x({r6[5][1], r6[4][1], r6[3][1], r6[2][1], r6[1][1], r6[0][1]}), .y(w1_a));
            pop6_lut6 uw1b (.x({1'b0,     r6[10][1], r6[9][1], r6[8][1], r6[7][1], r6[6][1]}), .y(w1_b));
            pop6_lut6 uw2a (.x({r6[5][2], r6[4][2], r6[3][2], r6[2][2], r6[1][2], r6[0][2]}), .y(w2_a));
            pop6_lut6 uw2b (.x({1'b0,     r6[10][2], r6[9][2], r6[8][2], r6[7][2], r6[6][2]}), .y(w2_b));

            reg [2:0] rw0a, rw0b, rw1a, rw1b, rw2a, rw2b;
            always @(posedge clk) begin
                if (rst) begin
                    rw0a <= 0; rw0b <= 0; rw1a <= 0; rw1b <= 0; rw2a <= 0; rw2b <= 0;
                end else if (en) begin
                    rw0a <= w0_a; rw0b <= w0_b;
                    rw1a <= w1_a; rw1b <= w1_b;
                    rw2a <= w2_a; rw2b <= w2_b;
                end
            end

            reg [6:0] acc_r;
            always @(posedge clk) begin
                if (rst) acc_r <= 7'd0;
                else if (en) acc_r <= ({4'd0, rw0a} + {4'd0, rw0b})
                                    + ({3'd0, rw1a, 1'b0} + {3'd0, rw1b, 1'b0})
                                    + ({2'd0, rw2a, 2'b00} + {2'd0, rw2b, 2'b00});
            end
            assign ch_red[c] = ^acc_r;
        end
    endgenerate

    // 3-stage pipelined XOR reduction tree (192 -> 32 -> 6 -> 1)
    reg [31:0] red_s1 = 32'd0;
    reg [5:0]  red_s2 = 6'd0;
    integer k;
    always @(posedge clk) begin
        if (rst) begin
            red_s1 <= 32'd0;
            red_s2 <= 6'd0;
            obs    <= 1'b0;
        end else if (en) begin
            for (k = 0; k < 32; k = k + 1)
                red_s1[k] <= ^ch_red[6*k +: 6];
            red_s2[0] <= ^red_s1[5:0];
            red_s2[1] <= ^red_s1[11:6];
            red_s2[2] <= ^red_s1[17:12];
            red_s2[3] <= ^red_s1[23:18];
            red_s2[4] <= ^red_s1[29:24];
            red_s2[5] <= ^red_s1[31:30];
            obs <= ^red_s2;
        end
    end
endmodule

module bnn12k_x16_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    wire [31:0] r0, r1;
    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0;
    wire        obs;

    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(run), .q(r1));

    bnn_const_lut_12288_x16 u_dut (.clk(clk), .rst(rst), .en(run), .x_bits({r1, r0}), .obs(obs));

    always @(posedge clk) begin
        if (rst) begin
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else if (start && !run && !done) begin
            run <= 1'b1; cnt <= 7'd0;
        end else if (run) begin
            sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
            cnt <= cnt + 7'd1;
            if (cnt == 7'd67) begin
                run <= 1'b0; done <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_bnn12k_x16 (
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
    assign gpio_in[30:28] = 3'b100; // distinct magic marker for x16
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

    bnn12k_x16_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
