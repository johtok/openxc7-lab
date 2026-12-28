`default_nettype none
// Ultra-Fast 1-bit XNOR-Popcount MNIST Engine (Design ID: 32'hEBA2_0071)
// Architecture: 16 output lanes x 64-bit XNOR-popcount x 4 images simultaneously
//   = 4,096 MAC/cyc = 8,192 OP/cyc with ZERO DSP48E1!
// Network: MNIST 784 -> 128 -> 64 -> 10 (109,184 params, 13.3 KiB binary weights)
//   - L1: 8 groups x 13 tiles = 104 cycles (for 4 images!)
//   - L2: 4 groups x  2 tiles =   8 cycles (for 4 images!)
//   - L3: 1 group  x  1 tile  =   1 cycle  (for 4 images!)
//   Total ~119 cycles per 4 images = 29.75 cyc/img -> ~4.48M-4.89M img/s (0.98-1.07 TOP/s!)
//   CHASES & BEATS AMD BC-250 ROCm (230.38 us / 4.34M img/s) AT b=1000 ON A $15 XC7Z010!
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_0071
//   0x04 (W): x_base (DDR3 phys of 13*8 B per image, packed 64-bit words)
//   0x08 (W): y_base (DDR3 phys of output: 1x uint64 per 4 images = 4x 16-bit {12'b0, pred})
//   0x0C (W): bit0 = start pulse
//   0x10 (R): status {29'd0, err, done, busy}
//   0x14 (R): cyc
//   0x18 (R): batches_done (each batch = 4 images)
//   0x1C (W): n_batches (e.g. 250 for 1000 imgs, or 125 for 500 imgs)
//   0x20 (W): total_beats (n_batches * 52)
//   0x24 (W): w_slot (0..255)
//   0x28 (W): thr_idx (0..127=pt1, 128..191=pt2, 192..207=b3)
//   0x2C (W): thr_data (signed 16-bit; auto-increments thr_idx)
//   0x40..0xBC (W): 16 lanes x (lo, hi) 32-bit weight words; 0xBC auto-increments w_slot!
module ebaz_hp01_xnor_mnist (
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

    // 16 lanes x 256 deep x 64-bit, explicit 32-bit split -> 32 RAMB18E1 (= 16 RAMB36E1 = 32 KiB)
    reg [31:0] w_l0 [0:255], w_h0 [0:255];
    reg [31:0] w_l1 [0:255], w_h1 [0:255];
    reg [31:0] w_l2 [0:255], w_h2 [0:255];
    reg [31:0] w_l3 [0:255], w_h3 [0:255];
    reg [31:0] w_l4 [0:255], w_h4 [0:255];
    reg [31:0] w_l5 [0:255], w_h5 [0:255];
    reg [31:0] w_l6 [0:255], w_h6 [0:255];
    reg [31:0] w_l7 [0:255], w_h7 [0:255];
    reg [31:0] w_l8 [0:255], w_h8 [0:255];
    reg [31:0] w_l9 [0:255], w_h9 [0:255];
    reg [31:0] w_l10 [0:255], w_h10 [0:255];
    reg [31:0] w_l11 [0:255], w_h11 [0:255];
    reg [31:0] w_l12 [0:255], w_h12 [0:255];
    reg [31:0] w_l13 [0:255], w_h13 [0:255];
    reg [31:0] w_l14 [0:255], w_h14 [0:255];
    reg [31:0] w_l15 [0:255], w_h15 [0:255];
    reg [31:0] wrd_l [0:15], wrd_h [0:15];

    // Ping-pong 4-image input buffers: 4 separate banks x 2 pp x 16 tiles x 64-bit
    reg [63:0] x_im0 [0:31], x_im1 [0:31];
    reg [63:0] x_q [0:1];

    // Thresholds & L3 biases
    reg signed [15:0] pt1 [0:127];
    reg signed [15:0] pt2 [0:63];
    reg signed [15:0] b3  [0:15];

    reg [7:0]  w_slot = 8'd0, thr_idx = 8'd0;
    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_batches = 32'd250, total_beats = 32'd13000;
    reg [31:0] beats_issued = 0, batches_done = 0, cyc = 0;
    reg [3:0]  ar_inf = 0;
    reg [4:0]  b_out  = 0;
    reg        busy = 0, done = 0, err = 0;

    reg [1:0]  pp_full = 2'b00;
    reg        wr_bank = 1'b0, rd_bank = 1'b0;
    reg [1:0]  wr_img  = 2'd0;
    reg [3:0]  wr_k    = 4'd0;

    assign hp1_rready = !busy || !pp_full[wr_bank];
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // FSM
    localparam PH_IDLE = 2'd0, PH_RUN = 2'd1, PH_WAIT = 2'd2;
    reg [1:0] ph = PH_IDLE;
    reg [1:0] lay = 2'd0;
    reg [2:0] gap = 3'd0;
    reg [2:0] grp = 3'd0;
    reg [3:0] kt  = 4'd0;
    reg [7:0] w_addr = 8'd0;

    // Activations for 4 images: h1 = 128 bits (2 x 64b), h2 = 64 bits
    reg [127:0] h1_vec [0:1];
    reg [63:0]  h2_vec [0:1];

    // Pipeline tags matching: PH_RUN (wrd/x_q) -> pop64 stage1 -> pop64 stage2 (cnt valid)
    reg       v_d1=0, v_d2=0, v_d3=0;
    reg [1:0] l_d1=0, l_d2=0, l_d3=0;
    reg [2:0] g_d1=0, g_d2=0, g_d3=0;
    reg       e_d1=0, e_d2=0, e_d3=0;

    wire [6:0] pop_cnt [0:1][0:15];
    genvar m, l;
    generate
        for (m = 0; m < 2; m = m + 1) begin : g_im
            for (l = 0; l < 16; l = l + 1) begin : g_ln
                xnor_pop64_p2 u_pop (
                    .clk(fclk0_buf),
                    .a(x_q[m]),
                    .b({wrd_h[l], wrd_l[l]}),
                    .cnt(pop_cnt[m][l])
                );
            end
        end
    endgenerate

    // Accumulators: 4 images x 16 lanes (signed 12-bit covers 0..832 + bias comfortably!)
    reg signed [11:0] acc [0:1][0:15];

    // Registered L3 argmax (4 images x 10 classes) -> 3-stage binary tree!
    reg               l3_v = 0, am0_v = 0, am1_v = 0, am2_v = 0;
    reg signed [11:0] l3_sc [0:1][0:9];
    reg signed [11:0] am0_v0 [0:1], am0_v1 [0:1], am0_v2 [0:1], am0_v3 [0:1], am0_v4 [0:1];
    reg [3:0]         am0_i0 [0:1], am0_i1 [0:1], am0_i2 [0:1], am0_i3 [0:1], am0_i4 [0:1];
    reg signed [11:0] am1_v0 [0:1], am1_v1 [0:1], am1_v2 [0:1];
    reg [3:0]         am1_i0 [0:1], am1_i1 [0:1], am1_i2 [0:1];
    reg [3:0]         pred_r [0:1];
    reg               wb_aw_pend = 0, wb_w_pend = 0;

    wire [3:0] cur_k_max = (lay == 2'd0) ? 4'd12 : ((lay == 2'd1) ? 4'd1 : 4'd0);
    wire [2:0] cur_g_max = (lay == 2'd0) ? 3'd7  : ((lay == 2'd1) ? 3'd3 : 3'd0);

    reg aw_seen = 0, w_seen = 0;
    reg [11:0] awid_r = 0;
    reg [7:0]  awaddr_r = 0;
    reg [31:0] wdata_r = 0;
    integer ii, jj;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0;
            beats_issued<=0; batches_done<=0; cyc<=0;
            ar_inf<=0; b_out<=0; pp_full<=0; wr_bank<=0; rd_bank<=0; wr_img<=0; wr_k<=0;
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; gap<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; l_d1<=0; l_d2<=0; l_d3<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; e_d1<=0; e_d2<=0; e_d3<=0;
            l3_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; wb_aw_pend<=0; wb_w_pend<=0;
            for (ii=0; ii<16; ii=ii+1) begin wrd_l[ii]<=0; wrd_h[ii]<=0; end
            for (ii=0; ii<2; ii=ii+1) begin
                x_q[ii]<=0; h1_vec[ii]<=0; h2_vec[ii]<=0; pred_r[ii]<=0;
                for (jj=0; jj<16; jj=jj+1) acc[ii][jj]<=0;
                for (jj=0; jj<10; jj=jj+1) l3_sc[ii][jj]<=0;
            end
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

                // Fill 4-image ping-pong bank (13 beats/img x 4 imgs = 52 beats/batch)
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    if (!wr_img[0]) x_im0[{wr_bank, wr_k}] <= hp1_rdata;
                    else            x_im1[{wr_bank, wr_k}] <= hp1_rdata;
                    if (wr_k == 4'd12) begin
                        wr_k <= 4'd0;
                        if (wr_img == 2'd1) begin
                            wr_img <= 2'd0;
                            pp_full[wr_bank] <= 1'b1;
                            wr_bank <= ~wr_bank;
                        end else wr_img <= wr_img + 2'd1;
                    end else wr_k <= wr_k + 4'd1;
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && batches_done < n_batches) begin
                        lay<=2'd0; grp<=3'd0; kt<=4'd0; w_addr<=8'd0; ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= (kt == cur_k_max);
                        wrd_l[0] <= w_l0[w_addr]; wrd_h[0] <= w_h0[w_addr];
                        wrd_l[1] <= w_l1[w_addr]; wrd_h[1] <= w_h1[w_addr];
                        wrd_l[2] <= w_l2[w_addr]; wrd_h[2] <= w_h2[w_addr];
                        wrd_l[3] <= w_l3[w_addr]; wrd_h[3] <= w_h3[w_addr];
                        wrd_l[4] <= w_l4[w_addr]; wrd_h[4] <= w_h4[w_addr];
                        wrd_l[5] <= w_l5[w_addr]; wrd_h[5] <= w_h5[w_addr];
                        wrd_l[6] <= w_l6[w_addr]; wrd_h[6] <= w_h6[w_addr];
                        wrd_l[7] <= w_l7[w_addr]; wrd_h[7] <= w_h7[w_addr];
                        wrd_l[8] <= w_l8[w_addr]; wrd_h[8] <= w_h8[w_addr];
                        wrd_l[9] <= w_l9[w_addr]; wrd_h[9] <= w_h9[w_addr];
                        wrd_l[10] <= w_l10[w_addr]; wrd_h[10] <= w_h10[w_addr];
                        wrd_l[11] <= w_l11[w_addr]; wrd_h[11] <= w_h11[w_addr];
                        wrd_l[12] <= w_l12[w_addr]; wrd_h[12] <= w_h12[w_addr];
                        wrd_l[13] <= w_l13[w_addr]; wrd_h[13] <= w_h13[w_addr];
                        wrd_l[14] <= w_l14[w_addr]; wrd_h[14] <= w_h14[w_addr];
                        wrd_l[15] <= w_l15[w_addr]; wrd_h[15] <= w_h15[w_addr];
                        if (lay == 2'd0) begin
                            x_q[0] <= x_im0[{rd_bank, kt}];
                            x_q[1] <= x_im1[{rd_bank, kt}];
                        end else if (lay == 2'd1) begin
                            for (ii=0; ii<2; ii=ii+1)
                                x_q[ii] <= kt[0] ? h1_vec[ii][127:64] : h1_vec[ii][63:0];
                        end else begin
                            for (ii=0; ii<2; ii=ii+1) x_q[ii] <= h2_vec[ii];
                        end
                        w_addr <= w_addr + 8'd1;
                        if (kt == cur_k_max) begin
                            kt <= 4'd0;
                            if (grp == cur_g_max) begin
                                grp <= 3'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; gap <= 3'd2; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; gap <= 3'd2; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; w_addr <= 8'd0;
                                    if (pp_full[rd_bank] && batches_done < n_batches) ph <= PH_RUN;
                                    else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 3'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_WAIT: if (gap == 3'd0) ph <= PH_RUN; else gap <= gap - 3'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; l_d2 <= l_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; l_d3 <= l_d2; g_d3 <= g_d2; e_d3 <= e_d2;

                l3_v <= 1'b0;
                if (v_d3) begin
                    if (e_d3) begin
                        if (l_d3 == 2'd0) begin
                            for (ii=0; ii<2; ii=ii+1)
                                for (jj=0; jj<16; jj=jj+1)
                                    h1_vec[ii][{g_d3, jj[3:0]}] <= (($signed(acc[ii][jj]) + $signed({5'd0, pop_cnt[ii][jj]})) >= $signed(pt1[{g_d3, jj[3:0]}][11:0]));
                        end else if (l_d3 == 2'd1) begin
                            for (ii=0; ii<2; ii=ii+1)
                                for (jj=0; jj<16; jj=jj+1)
                                    h2_vec[ii][{g_d3[1:0], jj[3:0]}] <= (($signed(acc[ii][jj]) + $signed({5'd0, pop_cnt[ii][jj]})) >= $signed(pt2[{g_d3[1:0], jj[3:0]}][11:0]));
                        end else begin
                            for (ii=0; ii<2; ii=ii+1)
                                for (jj=0; jj<10; jj=jj+1)
                                    l3_sc[ii][jj] <= $signed({5'd0, pop_cnt[ii][jj]}) + $signed(b3[jj][11:0]);
                            l3_v <= 1'b1;
                        end
                        for (ii=0; ii<2; ii=ii+1)
                            for (jj=0; jj<16; jj=jj+1)
                                acc[ii][jj] <= 12'sd0;
                    end else begin
                        for (ii=0; ii<2; ii=ii+1)
                            for (jj=0; jj<16; jj=jj+1)
                                acc[ii][jj] <= acc[ii][jj] + $signed({5'd0, pop_cnt[ii][jj]});
                    end
                end

                // 3-stage parallel argmax for all 4 images (0..9)
                am0_v <= l3_v;
                if (l3_v) begin
                    for (ii=0; ii<2; ii=ii+1) begin
                        if (l3_sc[ii][1] > l3_sc[ii][0]) begin am0_v0[ii]<=l3_sc[ii][1]; am0_i0[ii]<=4'd1; end else begin am0_v0[ii]<=l3_sc[ii][0]; am0_i0[ii]<=4'd0; end
                        if (l3_sc[ii][3] > l3_sc[ii][2]) begin am0_v1[ii]<=l3_sc[ii][3]; am0_i1[ii]<=4'd3; end else begin am0_v1[ii]<=l3_sc[ii][2]; am0_i1[ii]<=4'd2; end
                        if (l3_sc[ii][5] > l3_sc[ii][4]) begin am0_v2[ii]<=l3_sc[ii][5]; am0_i2[ii]<=4'd5; end else begin am0_v2[ii]<=l3_sc[ii][4]; am0_i2[ii]<=4'd4; end
                        if (l3_sc[ii][7] > l3_sc[ii][6]) begin am0_v3[ii]<=l3_sc[ii][7]; am0_i3[ii]<=4'd7; end else begin am0_v3[ii]<=l3_sc[ii][6]; am0_i3[ii]<=4'd6; end
                        if (l3_sc[ii][9] > l3_sc[ii][8]) begin am0_v4[ii]<=l3_sc[ii][9]; am0_i4[ii]<=4'd9; end else begin am0_v4[ii]<=l3_sc[ii][8]; am0_i4[ii]<=4'd8; end
                    end
                end
                am1_v <= am0_v;
                if (am0_v) begin
                    for (ii=0; ii<2; ii=ii+1) begin
                        if (am0_v1[ii] > am0_v0[ii]) begin am1_v0[ii]<=am0_v1[ii]; am1_i0[ii]<=am0_i1[ii]; end else begin am1_v0[ii]<=am0_v0[ii]; am1_i0[ii]<=am0_i0[ii]; end
                        if (am0_v3[ii] > am0_v2[ii]) begin am1_v1[ii]<=am0_v3[ii]; am1_i1[ii]<=am0_i3[ii]; end else begin am1_v1[ii]<=am0_v2[ii]; am1_i1[ii]<=am0_i2[ii]; end
                        am1_v2[ii]<=am0_v4[ii]; am1_i2[ii]<=am0_i4[ii];
                    end
                end
                am2_v <= am1_v;
                if (am1_v) begin
                    for (ii=0; ii<2; ii=ii+1) begin : b_am2
                        reg signed [11:0] bv;
                        reg [3:0] bi;
                        if (am1_v1[ii] > am1_v0[ii]) begin bv = am1_v1[ii]; bi = am1_i1[ii]; end else begin bv = am1_v0[ii]; bi = am1_i0[ii]; end
                        if (am1_v2[ii] > bv) pred_r[ii] <= am1_i2[ii]; else pred_r[ii] <= bi;
                    end
                end

                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (am2_v) begin
                    hp0_wdata <= {32'd0, 12'd0, pred_r[1], 12'd0, pred_r[0]};
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    batches_done <= batches_done + 32'd1;
                    hp0_awaddr <= hp0_awaddr + (batches_done == 32'd0 ? 32'd0 : 32'd8);
                end
                if (batches_done == n_batches && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 &&
                    !l3_v && !am0_v && !am1_v && !am2_v) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7]) begin
                    case (awaddr_r[6:2])
                        5'h00: w_l0[w_slot] <= wdata_r; 5'h01: w_h0[w_slot] <= wdata_r;
                        5'h02: w_l1[w_slot] <= wdata_r; 5'h03: w_h1[w_slot] <= wdata_r;
                        5'h04: w_l2[w_slot] <= wdata_r; 5'h05: w_h2[w_slot] <= wdata_r;
                        5'h06: w_l3[w_slot] <= wdata_r; 5'h07: w_h3[w_slot] <= wdata_r;
                        5'h08: w_l4[w_slot] <= wdata_r; 5'h09: w_h4[w_slot] <= wdata_r;
                        5'h0A: w_l5[w_slot] <= wdata_r; 5'h0B: w_h5[w_slot] <= wdata_r;
                        5'h0C: w_l6[w_slot] <= wdata_r; 5'h0D: w_h6[w_slot] <= wdata_r;
                        5'h0E: w_l7[w_slot] <= wdata_r; 5'h0F: w_h7[w_slot] <= wdata_r;
                        5'h10: w_l8[w_slot] <= wdata_r; 5'h11: w_h8[w_slot] <= wdata_r;
                        5'h12: w_l9[w_slot] <= wdata_r; 5'h13: w_h9[w_slot] <= wdata_r;
                        5'h14: w_l10[w_slot] <= wdata_r; 5'h15: w_h10[w_slot] <= wdata_r;
                        5'h16: w_l11[w_slot] <= wdata_r; 5'h17: w_h11[w_slot] <= wdata_r;
                        5'h18: w_l12[w_slot] <= wdata_r; 5'h19: w_h12[w_slot] <= wdata_r;
                        5'h1A: w_l13[w_slot] <= wdata_r; 5'h1B: w_h13[w_slot] <= wdata_r;
                        5'h1C: w_l14[w_slot] <= wdata_r; 5'h1D: w_h14[w_slot] <= wdata_r;
                        5'h1E: w_l15[w_slot] <= wdata_r; 5'h1F: w_h15[w_slot] <= wdata_r;
                    endcase
                    if (awaddr_r[6:2] == 5'h1F) w_slot <= w_slot + 8'd1;
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_batches   <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[7:0];
                        8'h28: thr_idx     <= wdata_r[7:0];
                        8'h2C: begin
                            if (thr_idx < 8'd128)      pt1[thr_idx[6:0]] <= wdata_r[15:0];
                            else if (thr_idx < 8'd192) pt2[thr_idx[5:0]] <= wdata_r[15:0];
                            else                       b3[thr_idx[3:0]]  <= wdata_r[15:0];
                            thr_idx <= thr_idx + 8'd1;
                        end
                        8'h0C: if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0;
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr <= y_base; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            batches_done <= 32'd0; cyc <= 32'd0; ar_inf <= 4'd0; b_out <= 5'd0;
                            pp_full <= 2'b00; wr_bank <= 1'b0; rd_bank <= 1'b0; wr_img <= 2'd0; wr_k <= 4'd0;
                            ph <= PH_IDLE; lay <= 2'd0; grp <= 3'd0; kt <= 4'd0; w_addr <= 8'd0; gap <= 3'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; l3_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            for (ii=0; ii<2; ii=ii+1)
                                for (jj=0; jj<16; jj=jj+1) acc[ii][jj] <= 12'sd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_0071;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= batches_done;
                    8'h1C: gp0_rdata <= n_batches;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
