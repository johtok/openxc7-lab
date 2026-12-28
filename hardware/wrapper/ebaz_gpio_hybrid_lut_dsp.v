`default_nettype none
// #2: Hybrid LUT + DSP Mega-Array for XC7Z010CLG400-1!
// Simultaneously runs:
//   - 160-channel qclone BNN (10,240 MAC/cyc = 20,480 OP/cyc) in fabric LUT6s
//   - 80/80 DSP48E1 UINT1 array (400 MAC/cyc = 800 OP/cyc, MREG=1 + 4-stg ptree)
// Total: 10,640 MAC/cyc (21,280 OP/cyc) across BOTH compute fabrics in parallel!
module bnn_const_lut_10240_qclone (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire [63:0] x_bits,
    output wire        obs
);
    localparam integer CH = 160;
    wire [CH-1:0] ch_red;

    (* keep = "true" *) reg [63:0] xq0 = 64'd0;
    (* keep = "true" *) reg [63:0] xq1 = 64'd0;
    (* keep = "true" *) reg [63:0] xq2 = 64'd0;
    (* keep = "true" *) reg [63:0] xq3 = 64'd0;
    always @(posedge clk) begin
        if (rst) begin
            xq0 <= 64'd0; xq1 <= 64'd0; xq2 <= 64'd0; xq3 <= 64'd0;
        end else if (en) begin
            xq0 <= x_bits; xq1 <= x_bits; xq2 <= x_bits; xq3 <= x_bits;
        end
    end

    genvar c, i;
    generate
        for (c = 0; c < CH; c = c + 1) begin : g_ch
            localparam [63:0] W = (64'h9E37_79B9_7F4A_7C15 * (c + 1)) ^ 64'hA5A5_5A5A_3C3C_C3C3;
            wire [63:0] x_loc = (c < 40) ? xq0 : (c < 80) ? xq1 : (c < 120) ? xq2 : xq3;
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

    assign obs = ^ch_red;
endmodule

module hybrid_lut_dsp_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    wire [31:0] r0, r1, r2, r3;
    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0;
    wire        obs_bnn, obs_dsp;

    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(run), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(run), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(run), .q(r3));

    // Engine A: 10,240 MAC/cyc LUT BNN
    bnn_const_lut_10240_qclone u_bnn (
        .clk(clk), .rst(rst), .en(run), .x_bits({r1, r0}), .obs(obs_bnn)
    );

    // Engine B: 400 MAC/cyc (80/80 DSP48E1) UINT1 array with 4-stage ptree
    wire [127:0] pool = {r3, r2, r1, r0};
    wire [399:0] a_comb;
    wire [79:0]  b_comb;
    genvar i;
    generate
        for (i = 0; i < 80; i = i + 1) begin : g_feed
            assign a_comb[5*i + 0] = pool[(i +  0) % 128] ^ pool[(3*i + 17) % 128];
            assign a_comb[5*i + 1] = pool[(i + 23) % 128] ^ pool[(5*i + 11) % 128];
            assign a_comb[5*i + 2] = pool[(i + 47) % 128] ^ pool[(7*i +  5) % 128];
            assign a_comb[5*i + 3] = pool[(i + 71) % 128] ^ pool[(3*i + 53) % 128];
            assign a_comb[5*i + 4] = pool[(i + 97) % 128] ^ pool[(5*i + 61) % 128];
            assign b_comb[i]       = pool[(2*i + 13) % 128];
        end
    endgenerate

    reg [399:0] a_r = 400'd0;
    reg [79:0]  b_r = 80'd0;
    always @(posedge clk) begin
        if (rst) begin a_r <= 400'd0; b_r <= 80'd0; end
        else if (run) begin a_r <= a_comb; b_r <= b_comb; end
    end

    sys_u1_400mac_ptree u_dsp (
        .clk(clk), .rst(rst), .en(run), .a_flat(a_r), .b_flat(b_r), .obs(obs_dsp)
    );

    wire obs = obs_bnn ^ obs_dsp;
    always @(posedge clk) begin
        if (rst) begin
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else if (start && !run && !done) begin
            run <= 1'b1; cnt <= 7'd0;
        end else if (run) begin
            sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
            cnt <= cnt + 7'd1;
            if (cnt == 7'd63) begin
                run <= 1'b0; done <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_hybrid_lut_dsp (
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
    assign gpio_in[30:28] = 3'b111; // distinct magic marker for hybrid LUT+DSP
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

    hybrid_lut_dsp_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
