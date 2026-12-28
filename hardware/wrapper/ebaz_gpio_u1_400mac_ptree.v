`default_nettype none
// 400-MAC/cycle UINT1 array (80/80 DSP48E1, MREG=1, PREG=1) with:
//   - Registered A/B DSP inputs (a_r, b_r)
//   - 4-stage pipelined grp_red XOR reduction tree (breaks the 80-col P -> ^grp_red path!)
module sys_u1_400mac_ptree (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire [399:0] a_flat,
    input  wire [79:0]  b_flat,
    output reg          obs = 1'b0
);
    localparam integer GROUPS = 80;
    wire [GROUPS-1:0] grp_red;

    genvar g;
    generate
        for (g = 0; g < GROUPS; g = g + 1) begin : g_grp
            wire a0 = a_flat[5*g + 0];
            wire a1 = a_flat[5*g + 1];
            wire a2 = a_flat[5*g + 2];
            wire a3 = a_flat[5*g + 3];
            wire a4 = a_flat[5*g + 4];
            wire b  = b_flat[g];
            reg  [4:0] acc0, acc1, acc2, acc3, acc4;

            always @(posedge clk) begin
                if (rst) begin
                    acc0 <= 5'd0; acc1 <= 5'd0; acc2 <= 5'd0; acc3 <= 5'd0; acc4 <= 5'd0;
                end else if (en) begin
                    acc0 <= acc0 + (a0 * b);
                    acc1 <= acc1 + (a1 * b);
                    acc2 <= acc2 + (a2 * b);
                    acc3 <= acc3 + (a3 * b);
                    acc4 <= acc4 + (a4 * b);
                end
            end

            assign grp_red[g] = (^acc0) ^ (^acc1) ^ (^acc2) ^ (^acc3) ^ (^acc4);
        end
    endgenerate

    // Stage 1: per-column register right next to each DSP48E1
    reg [79:0] grp_r = 80'd0;
    // Stage 2: 16 x 5-input XOR (fits in 1 LUT5 each)
    reg [15:0] s2_r  = 16'd0;
    // Stage 3: 4 x 4-input XOR (fits in 1 LUT4 each)
    reg [3:0]  s3_r  = 4'd0;

    integer k, j;
    always @(posedge clk) begin
        if (rst) begin
            grp_r <= 80'd0;
            s2_r  <= 16'd0;
            s3_r  <= 4'd0;
            obs   <= 1'b0;
        end else if (en) begin
            grp_r <= grp_red;
            for (k = 0; k < 16; k = k + 1)
                s2_r[k] <= ^grp_r[5*k +: 5];
            for (j = 0; j < 4; j = j + 1)
                s3_r[j] <= ^s2_r[4*j +: 4];
            obs <= ^s3_r;
        end
    end
endmodule

module wrap_sys_u1_400mac_ptree (input wire clk, rst, en, output wire obs);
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

    reg [399:0] a_r = 400'd0;
    reg [79:0]  b_r = 80'd0;
    always @(posedge clk) begin
        if (rst) begin a_r <= 400'd0; b_r <= 80'd0; end
        else if (en) begin a_r <= a_comb; b_r <= b_comb; end
    end

    sys_u1_400mac_ptree u (.clk(clk), .rst(rst), .en(en), .a_flat(a_r), .b_flat(b_r), .obs(obs));
endmodule

module u1_400mac_ptree_bist (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    output reg  [23:0] sig = 24'd0,
    output reg         done = 1'b0
);
    reg [5:0] count = 6'd0;
    reg       running = 1'b0;
    wire      obs;

    wrap_sys_u1_400mac_ptree u_dut (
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
            if (count == 6'd35) begin
                running <= 1'b0; done <= 1'b1;
            end
        end
    end
endmodule

module ebaz_gpio_u1_400mac_ptree (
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
    assign gpio_in[30:28] = 3'b010; // distinct magic marker for ptree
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

    u1_400mac_ptree_bist u_bist (
        .clk(fclk0_buf),
        .rst(gpio_out[2]),
        .start(gpio_out[3]),
        .sig(sig),
        .done(done)
    );
endmodule
`default_nettype wire
