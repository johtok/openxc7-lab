`default_nettype none
// Pipelined 400-MAC/cycle UINT1 array (80/80 DSP48E1, MREG=1 + registered A/B
// feed + 2-stage pipelined XOR reduction tree) to break past the 177.78 MHz wall!
module wrap_sys_u1_400mac_pipe (input wire clk, rst, en, output reg obs = 1'b0);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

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

    // Stage 1: register A/B inputs right before DSP48E1 (kills LFSR -> XOR -> DSP path!)
    reg [399:0] a_r = 400'd0;
    reg [79:0]  b_r = 80'd0;
    always @(posedge clk) begin
        if (rst) begin a_r <= 400'd0; b_r <= 80'd0; end
        else if (en) begin a_r <= a_comb; b_r <= b_comb; end
    end

    wire raw_obs;
    sys_u1_400mac_bcast u (.clk(clk), .rst(rst), .en(en), .a_flat(a_r), .b_flat(b_r), .obs(raw_obs));

    // Stage 2: register output before BIST signature fold
    reg obs_d = 1'b0;
    always @(posedge clk) begin
        if (rst) begin obs_d <= 1'b0; obs <= 1'b0; end
        else if (en) begin obs_d <= raw_obs; obs <= obs_d; end
    end
endmodule

module u1_400mac_pipe_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    reg [5:0] count = 6'd0;
    reg       running = 1'b0;
    wire      obs;

    wrap_sys_u1_400mac_pipe u_dut (
        .clk(clk), .rst(rst), .en(running), .obs(obs)
    );

    always @(posedge clk) begin
        if (rst) begin
            count <= 6'd0; running <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else if (start && !running && !done) begin
            running <= 1'b1; count <= 6'd0;
        end else if (running) begin
            sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
            count <= count + 6'd1;
            if (count == 6'd29) begin
                running <= 1'b0; done <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_u1_400mac_pipe (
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
    assign gpio_in[30:28] = 3'b001; // distinct magic marker for pipe!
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

    u1_400mac_pipe_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
