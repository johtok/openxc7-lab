`default_nettype none
// 4-bit GRAYSCALE MNIST 784->128->64->10 Engine (Design ID: 32'hEBA2_0081)
// Real 10k MNIST test accuracy: 96.58% (100.00% L1+L2 bit match vs PyTorch!)
// Architecture:
//   - L1 (784->128): 4-bit grayscale bit-plane popcount (8 lanes x 2 bit-planes/cyc, ZERO mul!)
//                    2*pop(xb & w) - pop(xb) weighted by (1,2,4,8); exact 416 cyc/img!
//   - L2 (128-> 64): 1-bit XNOR-popcount (8 lanes, 16 cyc/img!)
//   - L3 ( 64-> 10): INT8 weights x {-1,+1} h2 (8 add/sub/cyc -> 80 cyc/img, ZERO mul!)
//   - ZERO DSP48E1, 16 RAMB18E1 (W1/W2) + 2 RAMB18E1 (W3_i8), ~8,500 LUT!
//   - GP0 map:
//     0x00 (R): ID = 32'hEBA2_0081
//     0x04 (W): x_base   0x08 (W): y_base   0x0C (W): start
//     0x10 (R): status   0x14 (R): cyc      0x18 (R): imgs_done
//     0x1C (W): n_imgs   0x20 (W): total_beats (n_imgs * 52)
//     0x24 (W): w_slot (0..255)   0x28 (W): p_idx (0..127=it1, 128..191=pt2, 192..201=b3)
//     0x2C (W): p_data (signed 16b, auto-inc p_idx)
//     0x30 (W): w3_idx (0..79)    0x34 (W): w3_lo   0x38 (W): w3_hi (auto-inc w3_idx)
//     0x40..0x7C (W): 8 lanes x (lo, hi); 0x7C auto-inc w_slot
module ebaz_hp01_gray4_mnist_v2 (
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
    wire [3:0]  fclk, fclk_resetn;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    wire        gp0_aresetn;
    wire [11:0] gp0_awid, gp0_arid;
    reg  [11:0] gp0_bid = 12'd0, gp0_rid = 12'd0;
    wire [31:0] gp0_awaddr, gp0_araddr, gp0_wdata;
    wire [3:0]  gp0_wstrb;
    wire        gp0_awvalid, gp0_wvalid, gp0_bready, gp0_arvalid, gp0_rready;
    reg         gp0_awready = 1'b1, gp0_wready = 1'b1, gp0_bvalid = 1'b0;
    reg         gp0_arready = 1'b1, gp0_rvalid = 1'b0;
    reg  [31:0] gp0_rdata = 32'd0;

    wire        hp1_arready, hp1_rvalid, hp1_rlast;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    reg         hp1_arvalid = 1'b0;
    reg  [31:0] hp1_araddr  = 32'd0;
    reg  [5:0]  hp1_arid    = 6'd0;
    reg  [3:0]  hp1_arlen   = 4'd15;
    wire        hp1_rready;

    wire        hp0_awready, hp0_wready, hp0_bvalid;
    wire [1:0]  hp0_bresp;
    reg         hp0_awvalid = 1'b0, hp0_wvalid = 1'b0;
    reg  [31:0] hp0_awaddr  = 32'd0;
    reg  [63:0] hp0_wdata   = 64'd0;

    wire aresetn = gp0_aresetn & fclk_resetn[0];
    assign eth_txd = gem_txd[3:0];
    assign gpio_in[63:2] = 62'd0;

    BUFG u_fclk0_buf (.I(fclk[0]), .O(fclk0_buf));
    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 u_ps7 (
        .FCLKCLK(fclk), .FCLKRESETN(fclk_resetn),
        .MAXIGP0ACLK(fclk0_buf), .MAXIGP0ARESETN(gp0_aresetn),
        .MAXIGP0AWID(gp0_awid), .MAXIGP0AWADDR(gp0_awaddr), .MAXIGP0AWVALID(gp0_awvalid), .MAXIGP0AWREADY(gp0_awready),
        .MAXIGP0WID(), .MAXIGP0WDATA(gp0_wdata), .MAXIGP0WSTRB(gp0_wstrb), .MAXIGP0WLAST(),
        .MAXIGP0WVALID(gp0_wvalid), .MAXIGP0WREADY(gp0_wready),
        .MAXIGP0BID(gp0_bid), .MAXIGP0BRESP(2'b00), .MAXIGP0BVALID(gp0_bvalid), .MAXIGP0BREADY(gp0_bready),
        .MAXIGP0ARID(gp0_arid), .MAXIGP0ARADDR(gp0_araddr), .MAXIGP0ARVALID(gp0_arvalid), .MAXIGP0ARREADY(gp0_arready),
        .MAXIGP0RID(gp0_rid), .MAXIGP0RDATA(gp0_rdata), .MAXIGP0RRESP(2'b00), .MAXIGP0RLAST(1'b1),
        .MAXIGP0RVALID(gp0_rvalid), .MAXIGP0RREADY(gp0_rready),
        .SAXIGP0ACLK(1'b0), .SAXIGP1ACLK(1'b0),
        .SAXIHP0ACLK(fclk0_buf),
        .SAXIHP0AWID(6'd0), .SAXIHP0AWADDR(hp0_awaddr), .SAXIHP0AWLEN(4'd0),
        .SAXIHP0AWSIZE(3'd3), .SAXIHP0AWBURST(2'b01), .SAXIHP0AWLOCK(2'b00),
        .SAXIHP0AWCACHE(4'b0011), .SAXIHP0AWPROT(3'b000), .SAXIHP0AWQOS(4'd0),
        .SAXIHP0AWVALID(hp0_awvalid), .SAXIHP0AWREADY(hp0_awready),
        .SAXIHP0WID(6'd0), .SAXIHP0WDATA(hp0_wdata), .SAXIHP0WSTRB(8'hFF),
        .SAXIHP0WLAST(1'b1), .SAXIHP0WVALID(hp0_wvalid), .SAXIHP0WREADY(hp0_wready),
        .SAXIHP0BVALID(hp0_bvalid), .SAXIHP0BREADY(1'b1), .SAXIHP0BRESP(hp0_bresp),
        .SAXIHP0ARID(6'd0), .SAXIHP0ARADDR(32'd0), .SAXIHP0ARLEN(4'd0),
        .SAXIHP0ARSIZE(3'd3), .SAXIHP0ARBURST(2'b01), .SAXIHP0ARLOCK(2'b00),
        .SAXIHP0ARCACHE(4'b0011), .SAXIHP0ARPROT(3'b000), .SAXIHP0ARQOS(4'd0),
        .SAXIHP0ARVALID(1'b0), .SAXIHP0RREADY(1'b1),
        .SAXIHP1ACLK(fclk0_buf),
        .SAXIHP1ARID(hp1_arid), .SAXIHP1ARADDR(hp1_araddr), .SAXIHP1ARLEN(hp1_arlen),
        .SAXIHP1ARSIZE(3'd3), .SAXIHP1ARBURST(2'b01), .SAXIHP1ARLOCK(2'b00),
        .SAXIHP1ARCACHE(4'b0011), .SAXIHP1ARPROT(3'b000), .SAXIHP1ARQOS(4'd0),
        .SAXIHP1ARVALID(hp1_arvalid), .SAXIHP1ARREADY(hp1_arready),
        .SAXIHP1RDATA(hp1_rdata), .SAXIHP1RRESP(hp1_rresp),
        .SAXIHP1RLAST(hp1_rlast), .SAXIHP1RVALID(hp1_rvalid), .SAXIHP1RREADY(hp1_rready),
        .SAXIHP1AWID(6'd0), .SAXIHP1AWADDR(32'd0), .SAXIHP1AWLEN(4'd0),
        .SAXIHP1AWSIZE(3'd3), .SAXIHP1AWBURST(2'b01), .SAXIHP1AWLOCK(2'b00),
        .SAXIHP1AWCACHE(4'b0011), .SAXIHP1AWPROT(3'b000), .SAXIHP1AWQOS(4'd0),
        .SAXIHP1AWVALID(1'b0), .SAXIHP1WID(6'd0), .SAXIHP1WDATA(64'd0),
        .SAXIHP1WSTRB(8'd0), .SAXIHP1WLAST(1'b0), .SAXIHP1WVALID(1'b0), .SAXIHP1BREADY(1'b1),
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );

    // 1-bit W1/W2: 16 RAMB18E1 (explicit 32-bit split)
    reg [31:0] w_l0 [0:255], w_h0 [0:255];
    reg [31:0] w_l1 [0:255], w_h1 [0:255];
    reg [31:0] w_l2 [0:255], w_h2 [0:255];
    reg [31:0] w_l3 [0:255], w_h3 [0:255];
    reg [31:0] w_l4 [0:255], w_h4 [0:255];
    reg [31:0] w_l5 [0:255], w_h5 [0:255];
    reg [31:0] w_l6 [0:255], w_h6 [0:255];
    reg [31:0] w_l7 [0:255], w_h7 [0:255];
    reg [31:0] wrd_l [0:7], wrd_h [0:7];

    // INT8 W3: 80 x 64-bit (explicit 32-bit split -> 2 RAMB18E1)
    reg [31:0] w3_l [0:127], w3_h [0:127];
    reg [31:0] w3_ql = 32'd0, w3_qh = 32'd0;

    // Input ping-pong: 2 banks x 13 tiles x 4 bit-planes x 64-bit (b0,b1,b2,b3 -> 4 arrays)
    reg [63:0] xb0 [0:31], xb1 [0:31], xb2 [0:31], xb3 [0:31];
    reg [63:0] x_pa = 64'd0, x_pb = 64'd0;

    reg signed [15:0] it1 [0:127];
    reg signed [15:0] pt2 [0:63];
    reg signed [15:0] b3  [0:9];

    reg [7:0]  w_slot = 8'd0, p_idx = 8'd0;
    reg [6:0]  w3_idx = 7'd0;
    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd1000, total_beats = 32'd52000;
    reg [31:0] beats_issued = 0, imgs_done = 0, cyc = 0;
    reg [3:0]  ar_inf = 0;
    reg [4:0]  b_out  = 0;
    reg        busy = 0, done = 0, err = 0;

    reg [1:0]  pp_full = 2'b00;
    reg        wr_bank = 1'b0, rd_bank = 1'b0;
    reg [3:0]  wr_k = 4'd0;
    reg [1:0]  wr_bp = 2'd0;

    assign hp1_rready = !busy || !pp_full[wr_bank];
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    localparam PH_IDLE = 3'd0, PH_L1 = 3'd1, PH_WAIT1 = 3'd2, PH_L2 = 3'd3, PH_WAIT2 = 3'd4, PH_L3 = 3'd5;
    reg [2:0] ph = PH_IDLE;
    reg [2:0] gap = 3'd0;
    reg [3:0] grp = 4'd0, kt = 4'd0;
    reg       bp_hi = 1'b0;
    reg [7:0] w_addr = 8'd0;
    reg [3:0] l3_c = 4'd0, l3_w = 4'd0;
    reg [6:0] l3_addr = 7'd0;

    reg [127:0] h1_vec = 128'd0;
    reg [63:0]  h2_vec = 64'd0;

    reg       v_d1=0, v_d2=0, v_d3=0;
    reg       is_l1_d1=0, is_l1_d2=0, is_l1_d3=0;
    reg       bp_d1=0, bp_d2=0, bp_d3=0;
    reg [3:0] g_d1=0, g_d2=0, g_d3=0;
    reg       e_d1=0, e_d2=0, e_d3=0;

    // Shared popcount64 of x_pa and x_pb (computed ONCE, NOT 8x!)
    wire [6:0] pa_cnt, pb_cnt;
    bp_pop64_p2 u_pa (.clk(fclk0_buf), .is_l1(1'b1), .a(x_pa), .b(64'hFFFF_FFFF_FFFF_FFFF), .cnt(pa_cnt));
    bp_pop64_p2 u_pb (.clk(fclk0_buf), .is_l1(1'b1), .a(x_pb), .b(64'hFFFF_FFFF_FFFF_FFFF), .cnt(pb_cnt));

    wire [6:0] pop_a [0:7];
    wire [6:0] pop_b [0:7];
    genvar l;
    generate
        for (l = 0; l < 8; l = l + 1) begin : g_ln
            bp_pop64_p2 u_a (.clk(fclk0_buf), .is_l1(is_l1_d1), .a(x_pa), .b({wrd_h[l], wrd_l[l]}), .cnt(pop_a[l]));
            bp_pop64_p2 u_b (.clk(fclk0_buf), .is_l1(1'b1),     .a(x_pb), .b({wrd_h[l], wrd_l[l]}), .cnt(pop_b[l]));
        end
    endgenerate

    reg signed [15:0] acc [0:7];
    reg               l3_dv = 0, l3_de = 0, l3_sv = 0, l3_se = 0, l3_cv = 0;
    reg [3:0]         l3_sc_c = 4'd0, l3_cc = 4'd0;
    reg signed [15:0] l3_sum8_r = 16'sd0, l3_sc_r = 16'sd0;
    reg [3:0]         l3_dc = 4'd0;
    reg [2:0]         l3_dw = 3'd0;
    reg signed [15:0] l3_acc = 16'sd0;
    reg signed [15:0] best_val = -16'sd32768;
    reg [3:0]         best_idx = 4'd0;
    reg               wb_pend = 0, wb_aw_pend = 0, wb_w_pend = 0;

    // 8 parallel INT8 add/sub for L3 (h2 bit 1 -> +W3, bit 0 -> -W3)
    wire [7:0] l3_h8 = h2_vec[{l3_dw, 3'b000} +: 8];
    wire signed [7:0] w3_b [0:7];
    assign w3_b[0] = w3_ql[ 7: 0]; assign w3_b[1] = w3_ql[15: 8];
    assign w3_b[2] = w3_ql[23:16]; assign w3_b[3] = w3_ql[31:24];
    assign w3_b[4] = w3_qh[ 7: 0]; assign w3_b[5] = w3_qh[15: 8];
    assign w3_b[6] = w3_qh[23:16]; assign w3_b[7] = w3_qh[31:24];
    wire signed [15:0] l3_sum8 =
        (l3_h8[0] ? $signed({{8{w3_b[0][7]}}, w3_b[0]}) : -$signed({{8{w3_b[0][7]}}, w3_b[0]})) +
        (l3_h8[1] ? $signed({{8{w3_b[1][7]}}, w3_b[1]}) : -$signed({{8{w3_b[1][7]}}, w3_b[1]})) +
        (l3_h8[2] ? $signed({{8{w3_b[2][7]}}, w3_b[2]}) : -$signed({{8{w3_b[2][7]}}, w3_b[2]})) +
        (l3_h8[3] ? $signed({{8{w3_b[3][7]}}, w3_b[3]}) : -$signed({{8{w3_b[3][7]}}, w3_b[3]})) +
        (l3_h8[4] ? $signed({{8{w3_b[4][7]}}, w3_b[4]}) : -$signed({{8{w3_b[4][7]}}, w3_b[4]})) +
        (l3_h8[5] ? $signed({{8{w3_b[5][7]}}, w3_b[5]}) : -$signed({{8{w3_b[5][7]}}, w3_b[5]})) +
        (l3_h8[6] ? $signed({{8{w3_b[6][7]}}, w3_b[6]}) : -$signed({{8{w3_b[6][7]}}, w3_b[6]})) +
        (l3_h8[7] ? $signed({{8{w3_b[7][7]}}, w3_b[7]}) : -$signed({{8{w3_b[7][7]}}, w3_b[7]}));

    reg aw_seen = 0, w_seen = 0;
    reg [11:0] awid_r = 0;
    reg [7:0]  awaddr_r = 0;
    reg [31:0] wdata_r = 0;
    integer ii;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0;
            ar_inf<=0; b_out<=0; pp_full<=0; wr_bank<=0; rd_bank<=0; wr_k<=0; wr_bp<=0;
            ph<=PH_IDLE; gap<=0; grp<=0; kt<=0; bp_hi<=0; w_addr<=0; l3_c<=0; l3_w<=0; l3_addr<=0;
            h1_vec<=0; h2_vec<=0; x_pa<=0; x_pb<=0; w3_ql<=0; w3_qh<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; is_l1_d1<=0; is_l1_d2<=0; is_l1_d3<=0;
            bp_d1<=0; bp_d2<=0; bp_d3<=0; g_d1<=0; g_d2<=0; g_d3<=0; e_d1<=0; e_d2<=0; e_d3<=0;
            l3_dv<=0; l3_de<=0; l3_sv<=0; l3_se<=0; l3_cv<=0; l3_dc<=0; l3_dw<=0; l3_sc_c<=0; l3_cc<=0; l3_sum8_r<=0; l3_sc_r<=0; l3_acc<=0; best_val<=-16'sd32768; best_idx<=0;
            wb_pend<=0; wb_aw_pend<=0; wb_w_pend<=0;
            for (ii=0; ii<8; ii=ii+1) begin wrd_l[ii]<=0; wrd_h[ii]<=0; acc[ii]<=0; end
        end else begin
            case ({aw_fire, hp0_bvalid})
                2'b10: b_out <= b_out + 5'd1;
                2'b01: if (b_out > 5'd0) b_out <= b_out - 5'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bresp != 2'b00) err <= 1'b1;

            if (busy) begin
                cyc <= cyc + 32'd1;
                case ({ar_fire, rx1 && hp1_rlast})
                    2'b10: ar_inf <= ar_inf + 4'd1;
                    2'b01: if (ar_inf > 4'd0) ar_inf <= ar_inf - 4'd1;
                    default: ;
                endcase
                if (ar_fire) begin
                    hp1_araddr   <= hp1_araddr + ((hp1_arlen + 32'd1) << 3);
                    hp1_arid     <= (hp1_arid + 6'd1) & 6'd3;
                    beats_issued <= beats_issued - (hp1_arlen + 32'd1);
                    if (beats_issued <= (hp1_arlen + 32'd1) || (ar_inf + ((rx1 && hp1_rlast) ? 4'd0 : 4'd1)) >= 4'd4)
                        hp1_arvalid <= 1'b0;
                end else if (!hp1_arvalid && beats_issued > 32'd0 && ar_inf < 4'd4) begin
                    hp1_arlen   <= (beats_issued > 32'd16) ? 4'd15 : (beats_issued[3:0] - 4'd1);
                    hp1_arvalid <= 1'b1;
                end

                // Stream 52 beats/img: tile 0..12, bp 0..3
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    case (wr_bp)
                        2'd0: xb0[{wr_bank, wr_k}] <= hp1_rdata;
                        2'd1: xb1[{wr_bank, wr_k}] <= hp1_rdata;
                        2'd2: xb2[{wr_bank, wr_k}] <= hp1_rdata;
                        2'd3: xb3[{wr_bank, wr_k}] <= hp1_rdata;
                    endcase
                    if (wr_bp == 2'd3) begin
                        wr_bp <= 2'd0;
                        if (wr_k == 4'd12) begin
                            wr_k <= 4'd0; pp_full[wr_bank] <= 1'b1; wr_bank <= ~wr_bank;
                        end else wr_k <= wr_k + 4'd1;
                    end else wr_bp <= wr_bp + 2'd1;
                end

                v_d1 <= 1'b0;
                l3_dv <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && imgs_done < n_imgs) begin
                        grp<=0; kt<=0; bp_hi<=0; w_addr<=0; ph<=PH_L1;
                    end
                    PH_L1: begin
                        v_d1 <= 1'b1; is_l1_d1 <= 1'b1; bp_d1 <= bp_hi; g_d1 <= grp;
                        e_d1 <= (kt == 4'd12 && bp_hi);
                        wrd_l[0] <= w_l0[w_addr]; wrd_h[0] <= w_h0[w_addr];
                        wrd_l[1] <= w_l1[w_addr]; wrd_h[1] <= w_h1[w_addr];
                        wrd_l[2] <= w_l2[w_addr]; wrd_h[2] <= w_h2[w_addr];
                        wrd_l[3] <= w_l3[w_addr]; wrd_h[3] <= w_h3[w_addr];
                        wrd_l[4] <= w_l4[w_addr]; wrd_h[4] <= w_h4[w_addr];
                        wrd_l[5] <= w_l5[w_addr]; wrd_h[5] <= w_h5[w_addr];
                        wrd_l[6] <= w_l6[w_addr]; wrd_h[6] <= w_h6[w_addr];
                        wrd_l[7] <= w_l7[w_addr]; wrd_h[7] <= w_h7[w_addr];
                        if (!bp_hi) begin
                            x_pa <= xb0[{rd_bank, kt}]; x_pb <= xb1[{rd_bank, kt}];
                            bp_hi <= 1'b1;
                        end else begin
                            x_pa <= xb2[{rd_bank, kt}]; x_pb <= xb3[{rd_bank, kt}];
                            bp_hi <= 1'b0;
                            w_addr <= w_addr + 8'd1;
                            if (kt == 4'd12) begin
                                kt <= 4'd0;
                                if (grp == 4'd15) begin
                                    grp <= 4'd0;
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    gap <= 3'd3; ph <= PH_WAIT1;
                                end else grp <= grp + 4'd1;
                            end else kt <= kt + 4'd1;
                        end
                    end
                    PH_WAIT1: if (gap == 3'd0) ph <= PH_L2; else gap <= gap - 3'd1;
                    PH_L2: begin
                        v_d1 <= 1'b1; is_l1_d1 <= 1'b0; bp_d1 <= 1'b0; g_d1 <= grp;
                        e_d1 <= (kt == 4'd1);
                        wrd_l[0] <= w_l0[w_addr]; wrd_h[0] <= w_h0[w_addr];
                        wrd_l[1] <= w_l1[w_addr]; wrd_h[1] <= w_h1[w_addr];
                        wrd_l[2] <= w_l2[w_addr]; wrd_h[2] <= w_h2[w_addr];
                        wrd_l[3] <= w_l3[w_addr]; wrd_h[3] <= w_h3[w_addr];
                        wrd_l[4] <= w_l4[w_addr]; wrd_h[4] <= w_h4[w_addr];
                        wrd_l[5] <= w_l5[w_addr]; wrd_h[5] <= w_h5[w_addr];
                        wrd_l[6] <= w_l6[w_addr]; wrd_h[6] <= w_h6[w_addr];
                        wrd_l[7] <= w_l7[w_addr]; wrd_h[7] <= w_h7[w_addr];
                        x_pa <= kt[0] ? h1_vec[127:64] : h1_vec[63:0];
                        w_addr <= w_addr + 8'd1;
                        if (kt == 4'd1) begin
                            kt <= 4'd0;
                            if (grp == 4'd7) begin
                                grp <= 4'd0; gap <= 3'd3; ph <= PH_WAIT2;
                            end else grp <= grp + 4'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_WAIT2: if (gap == 3'd0) begin l3_c<=0; l3_w<=0; l3_addr<=0; ph<=PH_L3; end else gap <= gap - 3'd1;
                    PH_L3: begin
                        w3_ql <= w3_l[l3_addr]; w3_qh <= w3_h[l3_addr];
                        l3_dv <= 1'b1; l3_dc <= l3_c; l3_dw <= l3_w[2:0]; l3_de <= (l3_w == 4'd7);
                        l3_addr <= l3_addr + 7'd1;
                        if (l3_w == 4'd7) begin
                            l3_w <= 4'd0;
                            if (l3_c == 4'd9) begin
                                l3_c <= 4'd0;
                                ph <= PH_IDLE;
                            end else l3_c <= l3_c + 4'd1;
                        end else l3_w <= l3_w + 4'd1;
                    end
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; is_l1_d2 <= is_l1_d1; bp_d2 <= bp_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; is_l1_d3 <= is_l1_d2; bp_d3 <= bp_d2; g_d3 <= g_d2; e_d3 <= e_d2;

                if (v_d3) begin
                    if (is_l1_d3) begin : b_l1
                        integer j;
                        reg signed [15:0] ta, tb, comb;
                        for (j=0; j<8; j=j+1) begin
                            ta = $signed({8'd0, pop_a[j], 1'b0}) - $signed({9'd0, pa_cnt});
                            tb = $signed({8'd0, pop_b[j], 1'b0}) - $signed({9'd0, pb_cnt});
                            comb = bp_d3 ? ((ta <<< 2) + (tb <<< 3)) : (ta + (tb <<< 1));
                            if (e_d3) begin
                                h1_vec[{g_d3, j[2:0]}] <= (($signed(acc[j]) + comb) >= $signed(it1[{g_d3, j[2:0]}]));
                                acc[j] <= 16'sd0;
                            end else acc[j] <= acc[j] + comb;
                        end
                    end else begin : b_l2
                        integer j;
                        for (j=0; j<8; j=j+1) begin
                            if (e_d3) begin
                                h2_vec[{g_d3[2:0], j[2:0]}] <= (($signed(acc[j]) + $signed({9'd0, pop_a[j]})) >= $signed(pt2[{g_d3[2:0], j[2:0]}]));
                                acc[j] <= 16'sd0;
                            end else acc[j] <= acc[j] + $signed({9'd0, pop_a[j]});
                        end
                    end
                end

                // 3-stage pipelined L3: (1) register 8-input add/sub -> (2) acc/bias -> (3) argmax!
                l3_sv <= l3_dv; l3_se <= l3_de; l3_sc_c <= l3_dc;
                if (l3_dv) l3_sum8_r <= l3_sum8;
                l3_cv <= 1'b0;
                if (l3_sv) begin
                    if (l3_se) begin
                        l3_sc_r <= l3_acc + l3_sum8_r + $signed(b3[l3_sc_c]);
                        l3_cc   <= l3_sc_c;
                        l3_cv   <= 1'b1;
                        l3_acc  <= 16'sd0;
                    end else l3_acc <= l3_acc + l3_sum8_r;
                end
                if (l3_cv) begin
                    if (l3_cc == 4'd0 || l3_sc_r > best_val) begin best_val <= l3_sc_r; best_idx <= l3_cc; end
                    if (l3_cc == 4'd9) wb_pend <= 1'b1;
                end

                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (wb_pend && !wb_aw_pend && !wb_w_pend) begin
                    hp0_wdata <= {16'd0, best_val, 28'd0, best_idx};
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    wb_pend <= 1'b0;
                    imgs_done <= imgs_done + 32'd1;
                    hp0_awaddr <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                end
                if (imgs_done == n_imgs && !wb_pend && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 && !l3_dv && !l3_sv && !l3_cv) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7:6] == 2'b01) begin
                    case (awaddr_r[5:2])
                        4'h0: w_l0[w_slot] <= wdata_r; 4'h1: w_h0[w_slot] <= wdata_r;
                        4'h2: w_l1[w_slot] <= wdata_r; 4'h3: w_h1[w_slot] <= wdata_r;
                        4'h4: w_l2[w_slot] <= wdata_r; 4'h5: w_h2[w_slot] <= wdata_r;
                        4'h6: w_l3[w_slot] <= wdata_r; 4'h7: w_h3[w_slot] <= wdata_r;
                        4'h8: w_l4[w_slot] <= wdata_r; 4'h9: w_h4[w_slot] <= wdata_r;
                        4'hA: w_l5[w_slot] <= wdata_r; 4'hB: w_h5[w_slot] <= wdata_r;
                        4'hC: w_l6[w_slot] <= wdata_r; 4'hD: w_h6[w_slot] <= wdata_r;
                        4'hE: w_l7[w_slot] <= wdata_r;
                        4'hF: begin w_h7[w_slot] <= wdata_r; w_slot <= w_slot + 8'd1; end
                    endcase
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[7:0];
                        8'h28: p_idx       <= wdata_r[7:0];
                        8'h2C: begin
                            if (p_idx < 8'd128)      it1[p_idx[6:0]] <= wdata_r[15:0];
                            else if (p_idx < 8'd192) pt2[p_idx[5:0]] <= wdata_r[15:0];
                            else                     b3[p_idx[3:0]]  <= wdata_r[15:0];
                            p_idx <= p_idx + 8'd1;
                        end
                        8'h30: w3_idx <= wdata_r[6:0];
                        8'h34: w3_l[w3_idx] <= wdata_r;
                        8'h38: begin w3_h[w3_idx] <= wdata_r; w3_idx <= w3_idx + 7'd1; end
                        8'h0C: if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0;
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr <= y_base; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            imgs_done <= 32'd0; cyc <= 32'd0; ar_inf <= 4'd0; b_out <= 5'd0;
                            pp_full <= 2'b00; wr_bank <= 1'b0; rd_bank <= 1'b0; wr_k <= 4'd0; wr_bp <= 2'd0;
                            ph <= PH_IDLE; gap <= 3'd0; grp <= 4'd0; kt <= 4'd0; bp_hi <= 1'b0; w_addr <= 8'd0;
                            l3_c <= 4'd0; l3_w <= 4'd0; l3_addr <= 7'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; l3_dv<=0; l3_sv<=0; l3_cv<=0; wb_pend<=0; wb_aw_pend<=0; wb_w_pend<=0;
                            l3_acc<=0; best_val<=-16'sd32768; best_idx<=0;
                            for (ii=0; ii<8; ii=ii+1) acc[ii] <= 16'sd0;
                        end
                        default: ;
                    endcase
                end
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_0081;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= imgs_done;
                    8'h1C: gp0_rdata <= n_imgs;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
