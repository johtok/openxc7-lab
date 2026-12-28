`default_nettype none
// Phase 4A: 256-MAC/cyc Zero-DSP MXFP4 (E8M0 + 16x E2M1) array for XC7Z010CLG400-1!
// 16 parallel B=16 mxfp4_dot_blk lanes -> 256 exact E2M1xE2M1 MACs/cycle (512 OP/cyc),
// ZERO DSP48E1s, ZERO barrel shifters inside the MAC tree, pipelined XOR reduction!
module ebaz_gpio_mxfp4_mac (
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

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));

    reg  [6:0]  cnt = 7'd0;
    reg         run = 1'b0, done = 1'b0;
    reg  [23:0] sig = 24'd0;
    wire        rst = gpio_out[2];
    wire        start = gpio_out[3];

    wire [31:0] r0, r1;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(fclk0_buf), .rst(rst), .en(run), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(fclk0_buf), .rst(rst), .en(run), .q(r1));
    wire [63:0] pool = {r1, r0};

    localparam integer LANES = 16;
    wire [LANES-1:0] lane_red;
    genvar g;
    generate
        for (g = 0; g < LANES; g = g + 1) begin : g_blk
            wire signed [15:0] sum_q;
            wire signed [9:0]  exp_o;
            wire [63:0] a_loc = {pool[63-g:0], pool[63:64-g]};
            wire [63:0] b_loc = {pool[(g*3)%64 +: 16], pool[(g*5)%64 +: 16], pool[(g*7)%64 +: 16], pool[(g*11)%64 +: 16]};
            mxfp4_dot_blk #(.B(16)) u_blk (
                .clk(fclk0_buf), .rst(rst), .en(run),
                .exp_a(8'd127 + g[7:0]), .exp_b(8'd129 - g[7:0]),
                .a_vec(a_loc), .b_vec(b_loc),
                .sum_q42(sum_q), .exp_out(exp_o)
            );
            assign lane_red[g] = (^sum_q) ^ (^exp_o);
        end
    endgenerate

    reg [15:0] lred_r = 16'd0;
    reg [3:0]  s2_r   = 4'd0;
    reg        obs    = 1'b0;
    always @(posedge fclk0_buf) begin
        if (rst) begin
            lred_r <= 16'd0; s2_r <= 4'd0; obs <= 1'b0;
            cnt <= 7'd0; run <= 1'b0; done <= 1'b0; sig <= 24'd0;
        end else begin
            if (start && !run && !done) begin
                run <= 1'b1; cnt <= 7'd0;
            end else if (run) begin
                lred_r <= lane_red;
                s2_r[0] <= ^lred_r[3:0];
                s2_r[1] <= ^lred_r[7:4];
                s2_r[2] <= ^lred_r[11:8];
                s2_r[3] <= ^lred_r[15:12];
                obs <= ^s2_r;
                sig <= {sig[22:0], sig[23] ^ sig[18] ^ sig[12] ^ sig[5] ^ obs};
                cnt <= cnt + 7'd1;
                if (cnt == 7'd63) begin
                    run <= 1'b0; done <= 1'b1;
                end
            end
        end
    end

    assign eth_txd        = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[27:4]  = sig;
    assign gpio_in[30:28] = 3'b101;
    assign gpio_in[31]    = done;
    assign gpio_in[63:32] = 32'd0;

    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk), .MAXIGP0ACLK(fclk0_buf),
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );
endmodule
`default_nettype wire
