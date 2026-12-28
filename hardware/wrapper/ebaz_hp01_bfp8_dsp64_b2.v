`default_nettype none
// Reprogrammable BFP8 Batch-2 (64 DSP48E1 = 128 MAC/cyc = 256 OP/cyc!) Overlay
// Design ID: 32'hEBA2_00B3
//   - 2 images in parallel sharing the exact same 32 RAMB36E1 (128 KiB) weights!
//   - Pre-encoded sign-magnitude weights & inputs -> ZERO abs8() hardware!
//   - Exact pair-union 8-pixel zero-beat skip (z8) on L1 (50.3% skipped on MNIST!)
//   - Supports b=1 (odd tail auto-handled!) through b=128+ across all 4 models.
//
// GP0 register map (same as 0xEBA200B2):
//   0x00 (R): ID = 32'hEBA2_00B3
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * beats_per_img)
//   0x24 (W): w_slot (0..2047)
//   0x28 (W): {8'd0, k2_max[7:0], k1_max[7:0], k0_stride[7:0]}
//   0x2C (W): {8'd0, sh2[3:0], sh1[3:0], g1_max[7:0], g0_max[7:0]}
//   0x30 (W): bias_idx   0x34 (W): bias_data (24-bit signed, auto-inc)
//   0x38 (W): bpi_m1     0x3C (W): l2_base
//   0x40..0x7C (W): 16 x 32-bit weight words (8 lanes x {lo32, hi32}); 0x7C auto-inc w_slot!
module ebaz_hp01_bfp8_dsp64_b2 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function [7:0] relu_q8;
        input signed [23:0] val;
        input [3:0] shift;
        reg [22:0] a;
        begin
            if (val[23]) relu_q8 = 8'd0;
            else begin
                a = val[22:0] >> shift;
                if (|a[22:7]) relu_q8 = 8'd127;
                else          relu_q8 = {1'b0, a[6:0]};
            end
        end
    endfunction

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
        .SAXIHP1AWVALID(1'b0), .SAXIHP1WVALID(1'b0), .SAXIHP1BREADY(1'b1),
        .EMIOUART1RX(uart_rx), .EMIOUART1TX(uart_tx),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),   .EMIOENET0GMIIRXD({4'b0000, eth_rxd}),
        .EMIOENET0GMIIRXER(1'b0),       .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0GMIITXD(gem_txd),     .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0MDIOI(mdio_in),       .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn),      .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn)
    );

    // -------------------------------------------------------------------------
    // Shared Weight BRAM: 16 x (2048 x 32-bit) = 32 RAMB36E1 = 128 KiB
    // -------------------------------------------------------------------------
    (* ram_style = "block" *) reg [31:0] w0l [0:2047], w0h [0:2047];
    (* ram_style = "block" *) reg [31:0] w1l [0:2047], w1h [0:2047];
    (* ram_style = "block" *) reg [31:0] w2l [0:2047], w2h [0:2047];
    (* ram_style = "block" *) reg [31:0] w3l [0:2047], w3h [0:2047];
    (* ram_style = "block" *) reg [31:0] w4l [0:2047], w4h [0:2047];
    (* ram_style = "block" *) reg [31:0] w5l [0:2047], w5h [0:2047];
    (* ram_style = "block" *) reg [31:0] w6l [0:2047], w6h [0:2047];
    (* ram_style = "block" *) reg [31:0] w7l [0:2047], w7h [0:2047];

    // Ping-pong raw image-pair buffers (4 RAMB18E1 total: 2 banks x 128 x 64b x 2 imgs)
    (* ram_style = "block" *) reg [31:0] x0_l [0:255], x0_h [0:255];
    (* ram_style = "block" *) reg [31:0] x1_l [0:255], x1_h [0:255];
    (* ram_style = "distributed" *) reg [6:0] nz_k [0:255];
    reg [127:0] nz_bmp0 = 128'd0;

    // Hidden activations for img0 and img1: 128 x uint8 (ReLU >= 0 -> sgn=0!)
    (* ram_style = "distributed" *) reg [31:0] h1_0l [0:15], h1_0h [0:15];
    (* ram_style = "distributed" *) reg [31:0] h1_1l [0:15], h1_1h [0:15];
    (* ram_style = "distributed" *) reg [31:0] h2_0l [0:15], h2_0h [0:15];
    (* ram_style = "distributed" *) reg [31:0] h2_1l [0:15], h2_1h [0:15];

    // Shared biases (24-bit signed)
    (* ram_style = "distributed" *) reg signed [23:0] b0 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b1 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b2 [0:15];

    // Config & control
    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd0, total_beats = 32'd0;
    reg [10:0] w_slot = 11'd0;
    reg [7:0]  k0_stride = 8'd98, k1_max = 8'd15, k2_max = 8'd7;
    reg [7:0]  g0_max = 8'd15, g1_max = 8'd7;
    reg [3:0]  sh1 = 4'd9, sh2 = 4'd9;
    reg [8:0]  bias_idx = 9'd0;
    reg [6:0]  bpi_m1 = 7'd97;

    reg        busy = 1'b0, done = 1'b0, err = 1'b0, core_rst = 1'b0, more_imgs = 1'b0;
    reg [31:0] beats_issued = 32'd0, imgs_done = 32'd0, imgs_rx = 32'd0, cyc = 32'd0;
    reg [3:0]  ar_inf = 4'd0;
    reg [4:0]  b_out = 5'd0;
    reg [1:0]  pp_full = 2'b00;
    reg        pp_single [0:1];
    reg        wr_bank = 1'b0, rd_bank = 1'b0, wr_img = 1'b0;
    reg [6:0]  wr_idx = 7'd0;
    reg [7:0]  nz_wr = 8'd0;
    reg [7:0]  nz_cnt [0:1];

    localparam PH_IDLE = 2'd0, PH_RUN = 2'd1, PH_WAIT = 2'd2;
    reg [1:0]  ph = PH_IDLE, lay = 2'd0;
    reg [7:0]  grp = 8'd0, kt = 8'd0;
    reg [10:0] w_addr = 11'd0, l1_grp_base = 11'd0, l2_base = 11'd0;
    reg [2:0]  gap = 3'd0;

    // 6-cycle datapath alignment: 1 (BRAM rd) + 5 (dot8x8_sm_dsp32)
    reg [31:0] wrd_l [0:7], wrd_h [0:7];
    reg [31:0] x0_ql=0, x0_qh=0, x1_ql=0, x1_qh=0;
    reg [31:0] h_0ql=0, h_0qh=0, h_1ql=0, h_1qh=0;
    reg        x_is_l0_d1 = 1'b0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0, v_d6=0;
    reg [1:0]  l_d1=0, l_d2=0, l_d3=0, l_d4=0, l_d5=0, l_d6=0;
    reg [7:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0, g_d6=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0, e_d6=0;
    reg        cur_single = 1'b0;

    wire [511:0] w_sm = {
        wrd_h[7], wrd_l[7], wrd_h[6], wrd_l[6], wrd_h[5], wrd_l[5], wrd_h[4], wrd_l[4],
        wrd_h[3], wrd_l[3], wrd_h[2], wrd_l[2], wrd_h[1], wrd_l[1], wrd_h[0], wrd_l[0]
    };
    wire [63:0] xv0 = x_is_l0_d1 ? {x0_qh, x0_ql} : {h_0qh, h_0ql};
    wire [63:0] xv1 = x_is_l0_d1 ? {x1_qh, x1_ql} : {h_1qh, h_1ql};

    wire [55:0] x0_mag = {xv0[62:56], xv0[54:48], xv0[46:40], xv0[38:32], xv0[30:24], xv0[22:16], xv0[14:8], xv0[6:0]};
    wire [7:0]  x0_sgn = {xv0[63],    xv0[55],    xv0[47],    xv0[39],    xv0[31],    xv0[23],    xv0[15],   xv0[7]};
    wire [55:0] x1_mag = {xv1[62:56], xv1[54:48], xv1[46:40], xv1[38:32], xv1[30:24], xv1[22:16], xv1[14:8], xv1[6:0]};
    wire [7:0]  x1_sgn = {xv1[63],    xv1[55],    xv1[47],    xv1[39],    xv1[31],    xv1[23],    xv1[15],   xv1[7]};

    wire signed [18:0] sum0_q [0:7], sum1_q [0:7];
    bfp8_dot8x8_sm_dsp32 u_dot0 (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x0_mag), .x_sgn(x0_sgn),
        .sum0(sum0_q[0]), .sum1(sum0_q[1]), .sum2(sum0_q[2]), .sum3(sum0_q[3]),
        .sum4(sum0_q[4]), .sum5(sum0_q[5]), .sum6(sum0_q[6]), .sum7(sum0_q[7])
    );
    bfp8_dot8x8_sm_dsp32 u_dot1 (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x1_mag), .x_sgn(x1_sgn),
        .sum0(sum1_q[0]), .sum1(sum1_q[1]), .sum2(sum1_q[2]), .sum3(sum1_q[3]),
        .sum4(sum1_q[4]), .sum5(sum1_q[5]), .sum6(sum1_q[6]), .sum7(sum1_q[7])
    );

    reg signed [23:0] acc0 [0:7], acc1 [0:7];
    reg               pq_v = 1'b0;
    reg [1:0]         pq_l = 2'd0;
    reg [7:0]         pq_g = 8'd0;
    reg [3:0]         pq_sh = 4'd0;
    reg signed [23:0] pq0_val [0:7], pq1_val [0:7];

    // Argmax for img0 and img1
    reg signed [23:0] l3_0r [0:7], l3_1r [0:7];
    reg               l89_v = 1'b0;
    reg signed [23:0] l8_0r=0, l9_0r=0, l8_1r=0, l9_1r=0;
    reg               am_pre_v=0, am0_v=0, am1_v=0, am2_v=0;
    reg signed [23:0] am0_0v [0:3], am1_0v [0:1], am2_0v=0;
    reg [3:0]         am0_0i [0:3], am1_0i [0:1], am2_0i=0;
    reg signed [23:0] am0_1v [0:3], am1_1v [0:1], am2_1v=0;
    reg [3:0]         am0_1i [0:3], am1_1i [0:1], am2_1i=0;
    reg               l3_0_ready=0, l3_1_ready=0;
    reg signed [23:0] best89_0v=0, best89_1v=0;
    reg [3:0]         best89_0i=0, best89_1i=0;
    reg               wb_aw_pend=0, wb_w_pend=0;
    reg               wb_second_pend=0;
    reg [63:0]        wb_second_data=64'd0;

    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    assign hp1_rready = !pp_full[wr_bank];
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    wire hp1_is_nz = (hp1_rdata != 64'd0);
    wire pair_nz   = hp1_is_nz || nz_bmp0[wr_idx];
    wire is_last_rx_img = (imgs_rx + 32'd1 >= n_imgs);
    wire wr_nz_en  = rx1 && wr_img && (pair_nz || (wr_idx == bpi_m1 && nz_wr == 8'd0));
    wire [6:0] wr_nz_addr = (nz_wr == 8'd0) ? 7'd0 : nz_wr[6:0];

    wire [7:0] cur_k_max = (lay == 2'd0) ? (pp_single[rd_bank] ? bpi_m1 : (nz_cnt[rd_bank] - 8'd1))
                                         : ((lay == 2'd1) ? k1_max : k2_max);
    wire [7:0] cur_g_max = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 8'd1);
    wire [6:0] l1_x_idx  = pp_single[rd_bank] ? kt[6:0] : nz_k[{rd_bank, kt[6:0]}];
    wire [10:0] eff_w_addr = (lay == 2'd0) ? (l1_grp_base + {4'd0, l1_x_idx}) : w_addr;

    integer i;
    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; core_rst<=0; more_imgs<=0;
            beats_issued<=0; imgs_done<=0; imgs_rx<=0; cyc<=0;
            ar_inf<=0; b_out<=0; pp_full<=0; pp_single[0]<=0; pp_single[1]<=0;
            wr_bank<=0; rd_bank<=0; wr_img<=0; wr_idx<=0;
            nz_wr<=0; nz_cnt[0]<=0; nz_cnt[1]<=0; nz_bmp0<=0;
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; l1_grp_base<=0; l2_base<=0; gap<=0;
            x0_ql<=0; x0_qh<=0; x1_ql<=0; x1_qh<=0; h_0ql<=0; h_0qh<=0; h_1ql<=0; h_1qh<=0;
            x_is_l0_d1<=0; cur_single<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0; v_d6<=0;
            l_d1<=0; l_d2<=0; l_d3<=0; l_d4<=0; l_d5<=0; l_d6<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0; g_d6<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0; e_d6<=0;
            pq_v<=0; pq_l<=0; pq_g<=0; pq_sh<=0; l89_v<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
            l3_0_ready<=0; l3_1_ready<=0; wb_aw_pend<=0; wb_w_pend<=0; wb_second_pend<=0;
            for (i=0; i<8; i=i+1) begin
                wrd_l[i]<=0; wrd_h[i]<=0;
                acc0[i]<=0; acc1[i]<=0; pq0_val[i]<=0; pq1_val[i]<=0;
                l3_0r[i]<=0; l3_1r[i]<=0;
            end
        end else begin
            core_rst <= 1'b0;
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

                // DMA receive: pair img0 + img1 with union-z8 compaction!
                if (wr_nz_en) nz_k[{wr_bank, wr_nz_addr}] <= pair_nz ? wr_idx : 7'd0;
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    if (!wr_img) begin
                        x0_l[{wr_bank, wr_idx}] <= hp1_rdata[31:0];
                        x0_h[{wr_bank, wr_idx}] <= hp1_rdata[63:32];
                        nz_bmp0[wr_idx] <= hp1_is_nz;
                        if (wr_idx == bpi_m1) begin
                            wr_idx <= 7'd0;
                            imgs_rx <= imgs_rx + 32'd1;
                            if (is_last_rx_img) begin
                                pp_single[wr_bank] <= 1'b1;
                                pp_full[wr_bank]   <= 1'b1;
                                wr_bank <= ~wr_bank;
                            end else begin
                                wr_img <= 1'b1;
                                nz_wr  <= 8'd0;
                            end
                        end else wr_idx <= wr_idx + 7'd1;
                    end else begin
                        x1_l[{wr_bank, wr_idx}] <= hp1_rdata[31:0];
                        x1_h[{wr_bank, wr_idx}] <= hp1_rdata[63:32];
                        if (pair_nz) nz_wr <= nz_wr + 8'd1;
                        if (wr_idx == bpi_m1) begin
                            wr_idx <= 7'd0;
                            wr_img <= 1'b0;
                            imgs_rx <= imgs_rx + 32'd1;
                            nz_cnt[wr_bank] <= (nz_wr + (pair_nz ? 8'd1 : 8'd0) == 8'd0) ? 8'd1
                                             : (nz_wr + (pair_nz ? 8'd1 : 8'd0));
                            nz_wr <= 8'd0;
                            pp_single[wr_bank] <= 1'b0;
                            pp_full[wr_bank]   <= 1'b1;
                            wr_bank <= ~wr_bank;
                        end else wr_idx <= wr_idx + 7'd1;
                    end
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && more_imgs) begin
                        lay<=2'd0; grp<=8'd0; kt<=8'd0;
                        l1_grp_base<=11'd0; w_addr<=l2_base;
                        cur_single <= pp_single[rd_bank];
                        ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= (kt == cur_k_max);
                        wrd_l[0] <= w0l[eff_w_addr]; wrd_h[0] <= w0h[eff_w_addr];
                        wrd_l[1] <= w1l[eff_w_addr]; wrd_h[1] <= w1h[eff_w_addr];
                        wrd_l[2] <= w2l[eff_w_addr]; wrd_h[2] <= w2h[eff_w_addr];
                        wrd_l[3] <= w3l[eff_w_addr]; wrd_h[3] <= w3h[eff_w_addr];
                        wrd_l[4] <= w4l[eff_w_addr]; wrd_h[4] <= w4h[eff_w_addr];
                        wrd_l[5] <= w5l[eff_w_addr]; wrd_h[5] <= w5h[eff_w_addr];
                        wrd_l[6] <= w6l[eff_w_addr]; wrd_h[6] <= w6h[eff_w_addr];
                        wrd_l[7] <= w7l[eff_w_addr]; wrd_h[7] <= w7h[eff_w_addr];
                        x_is_l0_d1 <= (lay == 2'd0);
                        x0_ql <= x0_l[{rd_bank, l1_x_idx}]; x0_qh <= x0_h[{rd_bank, l1_x_idx}];
                        x1_ql <= x1_l[{rd_bank, l1_x_idx}]; x1_qh <= x1_h[{rd_bank, l1_x_idx}];
                        if (lay == 2'd1) begin
                            h_0ql <= h1_0l[kt[3:0]]; h_0qh <= h1_0h[kt[3:0]];
                            h_1ql <= h1_1l[kt[3:0]]; h_1qh <= h1_1h[kt[3:0]];
                        end else begin
                            h_0ql <= h2_0l[kt[3:0]]; h_0qh <= h2_0h[kt[3:0]];
                            h_1ql <= h2_1l[kt[3:0]]; h_1qh <= h2_1h[kt[3:0]];
                        end
                        if (lay != 2'd0) w_addr <= w_addr + 11'd1;
                        if (kt == cur_k_max) begin
                            kt <= 8'd0;
                            if (lay == 2'd0) l1_grp_base <= l1_grp_base + {3'd0, k0_stride};
                            if (grp == cur_g_max) begin
                                grp <= 8'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; w_addr <= l2_base; gap <= 3'd7; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; gap <= 3'd7; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; l1_grp_base <= 11'd0;
                                    if (pp_full[rd_bank] && more_imgs) begin
                                        cur_single <= pp_single[rd_bank];
                                        ph <= PH_RUN;
                                    end else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 8'd1;
                        end else kt <= kt + 8'd1;
                    end
                    PH_WAIT: if (gap == 3'd0) ph <= PH_RUN; else gap <= gap - 3'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; l_d2 <= l_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; l_d3 <= l_d2; g_d3 <= g_d2; e_d3 <= e_d2;
                v_d4 <= v_d3; l_d4 <= l_d3; g_d4 <= g_d3; e_d4 <= e_d3;
                v_d5 <= v_d4; l_d5 <= l_d4; g_d5 <= g_d4; e_d5 <= e_d4;
                v_d6 <= v_d5; l_d6 <= l_d5; g_d6 <= g_d5; e_d6 <= e_d5;

                pq_v <= 1'b0; am_pre_v <= 1'b0; l89_v <= 1'b0;
                if (v_d6) begin
                    if (e_d6) begin
                        if (l_d6 == 2'd0) begin
                            for (i=0; i<8; i=i+1) begin
                                pq0_val[i] <= acc0[i] + $signed({{5{sum0_q[i][18]}}, sum0_q[i]}) + b0[{g_d6[3:0], i[2:0]}];
                                pq1_val[i] <= acc1[i] + $signed({{5{sum1_q[i][18]}}, sum1_q[i]}) + b0[{g_d6[3:0], i[2:0]}];
                            end
                            pq_v <= 1'b1; pq_l <= 2'd0; pq_g <= g_d6; pq_sh <= sh1;
                        end else if (l_d6 == 2'd1) begin
                            for (i=0; i<8; i=i+1) begin
                                pq0_val[i] <= acc0[i] + $signed({{5{sum0_q[i][18]}}, sum0_q[i]}) + b1[{g_d6[3:0], i[2:0]}];
                                pq1_val[i] <= acc1[i] + $signed({{5{sum1_q[i][18]}}, sum1_q[i]}) + b1[{g_d6[3:0], i[2:0]}];
                            end
                            pq_v <= 1'b1; pq_l <= 2'd1; pq_g <= g_d6; pq_sh <= sh2;
                        end else begin
                            if (g_d6 == 8'd0) begin
                                for (i=0; i<8; i=i+1) begin
                                    l3_0r[i] <= acc0[i] + $signed({{5{sum0_q[i][18]}}, sum0_q[i]}) + b2[{1'b0, i[2:0]}];
                                    l3_1r[i] <= acc1[i] + $signed({{5{sum1_q[i][18]}}, sum1_q[i]}) + b2[{1'b0, i[2:0]}];
                                end
                                am_pre_v <= 1'b1;
                            end else begin
                                l8_0r <= acc0[0] + $signed({{5{sum0_q[0][18]}}, sum0_q[0]}) + b2[4'd8];
                                l9_0r <= acc0[1] + $signed({{5{sum0_q[1][18]}}, sum0_q[1]}) + b2[4'd9];
                                l8_1r <= acc1[0] + $signed({{5{sum1_q[0][18]}}, sum1_q[0]}) + b2[4'd8];
                                l9_1r <= acc1[1] + $signed({{5{sum1_q[1][18]}}, sum1_q[1]}) + b2[4'd9];
                                l89_v <= 1'b1;
                            end
                        end
                        for (i=0; i<8; i=i+1) begin acc0[i] <= 24'sd0; acc1[i] <= 24'sd0; end
                    end else begin
                        for (i=0; i<8; i=i+1) begin
                            acc0[i] <= acc0[i] + $signed({{5{sum0_q[i][18]}}, sum0_q[i]});
                            acc1[i] <= acc1[i] + $signed({{5{sum1_q[i][18]}}, sum1_q[i]});
                        end
                    end
                end

                if (pq_v) begin : b_enc
                    reg [31:0] p0l, p0h, p1l, p1h;
                    p0l = {relu_q8(pq0_val[3], pq_sh), relu_q8(pq0_val[2], pq_sh), relu_q8(pq0_val[1], pq_sh), relu_q8(pq0_val[0], pq_sh)};
                    p0h = {relu_q8(pq0_val[7], pq_sh), relu_q8(pq0_val[6], pq_sh), relu_q8(pq0_val[5], pq_sh), relu_q8(pq0_val[4], pq_sh)};
                    p1l = {relu_q8(pq1_val[3], pq_sh), relu_q8(pq1_val[2], pq_sh), relu_q8(pq1_val[1], pq_sh), relu_q8(pq1_val[0], pq_sh)};
                    p1h = {relu_q8(pq1_val[7], pq_sh), relu_q8(pq1_val[6], pq_sh), relu_q8(pq1_val[5], pq_sh), relu_q8(pq1_val[4], pq_sh)};
                    if (pq_l == 2'd0) begin
                        h1_0l[pq_g[3:0]] <= p0l; h1_0h[pq_g[3:0]] <= p0h;
                        h1_1l[pq_g[3:0]] <= p1l; h1_1h[pq_g[3:0]] <= p1h;
                    end else begin
                        h2_0l[pq_g[3:0]] <= p0l; h2_0h[pq_g[3:0]] <= p0h;
                        h2_1l[pq_g[3:0]] <= p1l; h2_1h[pq_g[3:0]] <= p1h;
                    end
                end

                if (l89_v) begin
                    if (l9_0r > l8_0r) begin best89_0v <= l9_0r; best89_0i <= 4'd9; end else begin best89_0v <= l8_0r; best89_0i <= 4'd8; end
                    if (l9_1r > l8_1r) begin best89_1v <= l9_1r; best89_1i <= 4'd9; end else begin best89_1v <= l8_1r; best89_1i <= 4'd8; end
                    l3_1_ready <= 1'b1;
                end
                am0_v <= am_pre_v;
                if (am_pre_v) begin
                    for (i=0; i<4; i=i+1) begin
                        if (l3_0r[2*i+1] > l3_0r[2*i]) begin am0_0v[i] <= l3_0r[2*i+1]; am0_0i[i] <= {1'b0, i[1:0], 1'b1}; end
                        else                           begin am0_0v[i] <= l3_0r[2*i];   am0_0i[i] <= {1'b0, i[1:0], 1'b0}; end
                        if (l3_1r[2*i+1] > l3_1r[2*i]) begin am0_1v[i] <= l3_1r[2*i+1]; am0_1i[i] <= {1'b0, i[1:0], 1'b1}; end
                        else                           begin am0_1v[i] <= l3_1r[2*i];   am0_1i[i] <= {1'b0, i[1:0], 1'b0}; end
                    end
                end
                am1_v <= am0_v;
                if (am0_v) begin
                    if (am0_0v[1] > am0_0v[0]) begin am1_0v[0] <= am0_0v[1]; am1_0i[0] <= am0_0i[1]; end else begin am1_0v[0] <= am0_0v[0]; am1_0i[0] <= am0_0i[0]; end
                    if (am0_0v[3] > am0_0v[2]) begin am1_0v[1] <= am0_0v[3]; am1_0i[1] <= am0_0i[3]; end else begin am1_0v[1] <= am0_0v[2]; am1_0i[1] <= am0_0i[2]; end
                    if (am0_1v[1] > am0_1v[0]) begin am1_1v[0] <= am0_1v[1]; am1_1i[0] <= am0_1i[1]; end else begin am1_1v[0] <= am0_1v[0]; am1_1i[0] <= am0_1i[0]; end
                    if (am0_1v[3] > am0_1v[2]) begin am1_1v[1] <= am0_1v[3]; am1_1i[1] <= am0_1i[3]; end else begin am1_1v[1] <= am0_1v[2]; am1_1i[1] <= am0_1i[2]; end
                end
                am2_v <= am1_v;
                if (am1_v) begin
                    if (am1_0v[1] > am1_0v[0]) begin am2_0v <= am1_0v[1]; am2_0i <= am1_0i[1]; end else begin am2_0v <= am1_0v[0]; am2_0i <= am1_0i[0]; end
                    if (am1_1v[1] > am1_1v[0]) begin am2_1v <= am1_1v[1]; am2_1i <= am1_1i[1]; end else begin am2_1v <= am1_1v[0]; am2_1i <= am1_1i[0]; end
                    l3_0_ready <= 1'b1;
                end

                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end

                if (wb_second_pend && !wb_aw_pend && !wb_w_pend) begin
                    hp0_wdata   <= wb_second_data;
                    hp0_awaddr  <= hp0_awaddr + 32'd8;
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend  <= 1'b1; wb_w_pend  <= 1'b1;
                    wb_second_pend <= 1'b0;
                    imgs_done <= imgs_done + 32'd1;
                    if (imgs_done + 32'd1 >= n_imgs) more_imgs <= 1'b0;
                end else if (l3_0_ready && l3_1_ready && !wb_aw_pend && !wb_w_pend && !wb_second_pend) begin : b_wb
                    reg signed [23:0] fv0, fv1;
                    reg [3:0] fi0, fi1;
                    if (best89_0v > am2_0v) begin fv0 = best89_0v; fi0 = best89_0i; end else begin fv0 = am2_0v; fi0 = am2_0i; end
                    if (best89_1v > am2_1v) begin fv1 = best89_1v; fi1 = best89_1i; end else begin fv1 = am2_1v; fi1 = am2_1i; end
                    hp0_wdata   <= {8'd0, fv0, 28'd0, fi0};
                    hp0_awaddr  <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend  <= 1'b1; wb_w_pend  <= 1'b1;
                    l3_0_ready  <= 1'b0; l3_1_ready <= 1'b0;
                    imgs_done   <= imgs_done + 32'd1;
                    if (imgs_done + 32'd1 >= n_imgs) more_imgs <= 1'b0;
                    else begin
                        wb_second_data <= {8'd0, fv1, 28'd0, fi1};
                        wb_second_pend <= 1'b1;
                    end
                end

                if (!more_imgs && !wb_aw_pend && !wb_w_pend && !wb_second_pend && b_out == 5'd0 &&
                    !pq_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l89_v && !l3_0_ready && !l3_1_ready) begin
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
                        4'd0:  w0l[w_slot] <= wdata_r;
                        4'd1:  w0h[w_slot] <= wdata_r;
                        4'd2:  w1l[w_slot] <= wdata_r;
                        4'd3:  w1h[w_slot] <= wdata_r;
                        4'd4:  w2l[w_slot] <= wdata_r;
                        4'd5:  w2h[w_slot] <= wdata_r;
                        4'd6:  w3l[w_slot] <= wdata_r;
                        4'd7:  w3h[w_slot] <= wdata_r;
                        4'd8:  w4l[w_slot] <= wdata_r;
                        4'd9:  w4h[w_slot] <= wdata_r;
                        4'd10: w5l[w_slot] <= wdata_r;
                        4'd11: w5h[w_slot] <= wdata_r;
                        4'd12: w6l[w_slot] <= wdata_r;
                        4'd13: w6h[w_slot] <= wdata_r;
                        4'd14: w7l[w_slot] <= wdata_r;
                        4'd15: begin w7h[w_slot] <= wdata_r; w_slot <= w_slot + 11'd1; end
                    endcase
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[10:0];
                        8'h28: begin
                            k0_stride <= wdata_r[7:0];
                            k1_max    <= wdata_r[15:8];
                            k2_max    <= wdata_r[23:16];
                        end
                        8'h2C: begin
                            g0_max <= wdata_r[7:0];
                            g1_max <= wdata_r[15:8];
                            sh1    <= wdata_r[19:16];
                            sh2    <= wdata_r[23:20];
                        end
                        8'h30: bias_idx <= wdata_r[8:0];
                        8'h34: begin
                            if (bias_idx < 9'd128)      b0[bias_idx[6:0]] <= wdata_r[23:0];
                            else if (bias_idx < 9'd256) b1[bias_idx[6:0]] <= wdata_r[23:0];
                            else                        b2[bias_idx[3:0]] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 9'd1;
                        end
                        8'h38: bpi_m1  <= wdata_r[6:0];
                        8'h3C: l2_base <= wdata_r[10:0];
                        8'h0C: if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0; core_rst <= 1'b1;
                            more_imgs <= (n_imgs != 32'd0);
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr <= y_base; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            imgs_done <= 32'd0; imgs_rx <= 32'd0; cyc <= 32'd0; ar_inf <= 4'd0; b_out <= 5'd0;
                            pp_full <= 2'b00; pp_single[0] <= 1'b0; pp_single[1] <= 1'b0;
                            wr_bank <= 1'b0; rd_bank <= 1'b0; wr_img <= 1'b0; wr_idx <= 7'd0;
                            nz_wr <= 8'd0; nz_cnt[0] <= 8'd0; nz_cnt[1] <= 8'd0;
                            ph <= PH_IDLE; lay <= 2'd0; grp <= 8'd0; kt <= 8'd0;
                            l1_grp_base <= 11'd0; w_addr <= l2_base; gap <= 3'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0; v_d6<=0;
                            pq_v<=0; l89_v<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
                            l3_0_ready<=0; l3_1_ready<=0; wb_aw_pend<=0; wb_w_pend<=0; wb_second_pend<=0;
                            x_is_l0_d1<=0; cur_single<=0;
                            for (i=0; i<8; i=i+1) begin acc0[i] <= 24'sd0; acc1[i] <= 24'sd0; end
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
                    8'h00: gp0_rdata <= 32'hEBA2_00B3;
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
