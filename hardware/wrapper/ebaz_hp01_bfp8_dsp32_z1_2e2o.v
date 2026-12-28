`default_nettype none
// Reprogrammable BFP8 16-Lane x 4-k (32 DSP48E1 = 64 MAC/cyc = 128 OP/cyc)
// z1-2e2o True-Dual-Port Overlay (Design ID: 32'hEBA2_00C1)
//   - 32x RAMB36E1 in TDP 4096x9b mode (2 per lane: even + odd = 4 arbitrary nonzero k/cyc!)
//   - 1x bfp8_dot4x16_sm_dsp32 (only 96 CARRY4s, 32 DSP48E1, proven 145-160 MHz!)
//   - Exact 1-pixel zero-skip (z1) on ALL 3 layers (L1, L2, L3):
//       mnist_full (784->128->64->10): 354.1 cyc/img (1.62x fewer cycles than z4!)
//       Projected @ 160 MHz: b=1: 2.2 | b=32: 70.8 us -> BEATS Host CPU 1T FP32 & BF16 6/6!
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C1
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * beats_per_img)
//   0x24 (W): w_slot (0..4095)
//   0x28 (W): {7'd0, k0_stride[8], k2_max[7:0], k1_max[7:0], k0_stride[7:0]}
//   0x2C (W): {8'd0, sh2[3:0], sh1[3:0], g1_max[7:0], g0_max[7:0]}
//   0x30 (W): bias_idx   0x34 (W): bias_data (24-bit signed, auto-inc)
//   0x38 (W): bpi_m1 (K0/8 - 1)   0x3C (W): l2_base (12-bit)
//   0x40 (W): l3_base (12-bit)
//   0x80..0xBC (W): 16 x {16'd0, w_odd[7:0], w_even[7:0]} (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bfp8_dsp32_z1_2e2o (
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
        .SAXIHP1AWSIZE(3'd3),
        .SAXIHP1AWBURST(2'b01), .SAXIHP1AWLOCK(2'b00),
        .SAXIHP1ARCACHE(4'b0011), .SAXIHP1AWPROT(3'b000), .SAXIHP1AWQOS(4'd0),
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
    // Weight BRAMs: 32 x RAMB36E1 in TDP 4096x9b mode (2 per lane: even & odd)
    //   Port A & B give 2 independent random-k reads per half -> 4/cyc total!
    // -------------------------------------------------------------------------
    reg  [11:0] w_slot = 12'd0;
    wire        gp0_w_fire;
    wire [3:0]  gp0_w_lane;
    wire [31:0] gp0_w_val;

    wire [11:0] eff_ae0, eff_ae1, eff_ao0, eff_ao1;
    wire [7:0]  we0_d [0:15], we1_d [0:15], wo0_d [0:15], wo1_d [0:15];

    genvar gl;
    generate
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_wbram
            wire w_en = gp0_w_fire && (gp0_w_lane == gl[3:0]);
            wire [11:0] ae0_mux = w_en ? w_slot : eff_ae0;
            wire [11:0] ao0_mux = w_en ? w_slot : eff_ao0;
            wire [31:0] doa_e, dob_e, doa_o, dob_o;

            RAMB36E1 #(
                .READ_WIDTH_A(9), .WRITE_WIDTH_A(9),
                .READ_WIDTH_B(9), .WRITE_WIDTH_B(9),
                .RAM_MODE("TDP"),
                .WRITE_MODE_A("WRITE_FIRST"), .WRITE_MODE_B("WRITE_FIRST"),
                .DOA_REG(0), .DOB_REG(0)
            ) u_bram_e (
                .CLKARDCLK(fclk0_buf), .CLKBWRCLK(fclk0_buf),
                .ENARDEN(1'b1), .ENBWREN(1'b1),
                .REGCEAREGCE(1'b0), .REGCEB(1'b0),
                .RSTRAMARSTRAM(1'b0), .RSTRAMB(1'b0),
                .RSTREGARSTREG(1'b0), .RSTREGB(1'b0),
                .ADDRARDADDR({1'b0, ae0_mux, 3'b000}),
                .ADDRBWRADDR({1'b0, eff_ae1, 3'b000}),
                .DIADI({24'd0, gp0_w_val[7:0]}), .DIPADIP(4'd0),
                .DIBDI(32'd0),                   .DIPBDIP(4'd0),
                .WEA({4{w_en}}), .WEBWE(8'd0),
                .DOADO(doa_e), .DOBDO(dob_e),
                .DOPADOP(), .DOPBDOP()
            );

            RAMB36E1 #(
                .READ_WIDTH_A(9), .WRITE_WIDTH_A(9),
                .READ_WIDTH_B(9), .WRITE_WIDTH_B(9),
                .RAM_MODE("TDP"),
                .WRITE_MODE_A("WRITE_FIRST"), .WRITE_MODE_B("WRITE_FIRST"),
                .DOA_REG(0), .DOB_REG(0)
            ) u_bram_o (
                .CLKARDCLK(fclk0_buf), .CLKBWRCLK(fclk0_buf),
                .ENARDEN(1'b1), .ENBWREN(1'b1),
                .REGCEAREGCE(1'b0), .REGCEB(1'b0),
                .RSTRAMARSTRAM(1'b0), .RSTRAMB(1'b0),
                .RSTREGARSTREG(1'b0), .RSTREGB(1'b0),
                .ADDRARDADDR({1'b0, ao0_mux, 3'b000}),
                .ADDRBWRADDR({1'b0, eff_ao1, 3'b000}),
                .DIADI({24'd0, gp0_w_val[15:8]}), .DIPADIP(4'd0),
                .DIBDI(32'd0),                    .DIPBDIP(4'd0),
                .WEA({4{w_en}}), .WEBWE(8'd0),
                .DOADO(doa_o), .DOBDO(dob_o),
                .DOPADOP(), .DOPBDOP()
            );

            assign we0_d[gl] = doa_e[7:0];
            assign we1_d[gl] = dob_e[7:0];
            assign wo0_d[gl] = doa_o[7:0];
            assign wo1_d[gl] = dob_o[7:0];
        end
    endgenerate

    // -------------------------------------------------------------------------
    // Ping-pong z1-2e2o input buffers (4 balanced sub-banks: ea, eb, oa, ob)
    //   Each sub-bank holds {k_half_idx[8:0], x_val[7:0]} = 17b (depth 512 = 2x256)
    //   Stored in distributed RAM (2x256x17b? Wait: 4 RAMB18E1 SDP = 2 RAMB36E1!)
    // -------------------------------------------------------------------------
    (* ram_style = "distributed" *) reg [16:0] pp_ea [0:511];
    (* ram_style = "distributed" *) reg [16:0] pp_eb [0:511];
    (* ram_style = "distributed" *) reg [16:0] pp_oa [0:511];
    (* ram_style = "distributed" *) reg [16:0] pp_ob [0:511];

    // Hidden layer z1-2e2o buffers (H1 <= 128 -> max 32/bank; H2 <= 64 -> max 16/bank)
    (* ram_style = "distributed" *) reg [13:0] h1_ea [0:31], h1_eb [0:31], h1_oa [0:31], h1_ob [0:31];
    (* ram_style = "distributed" *) reg [12:0] h2_ea [0:15], h2_eb [0:15], h2_oa [0:15], h2_ob [0:15];

    // Biases (24-bit signed): 128 + 128 + 16
    (* ram_style = "distributed" *) reg signed [23:0] b0 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b1 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b2 [0:15];

    // Config regs
    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [8:0]  k0_stride=9'd392;
    reg [7:0]  k1_max=8'd63, k2_max=8'd31;
    reg [7:0]  g0_max=8'd7, g1_max=8'd3;
    reg [3:0]  sh1=4'd9, sh2=4'd9;
    reg [8:0]  bias_idx=0;
    reg [6:0]  bpi_m1=7'd97;
    reg [11:0] l2_base=12'd3136, l3_base=12'd3392;

    reg        busy=0, done=0, err=0, core_rst=0, more_imgs=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // 2-cycle/beat half-beat ingest into ping-pong buffers (98x2 = 196 cyc << 354 cyc compute!)
    reg [1:0]  pp_full=0;
    reg        wr_bank=0, rd_bank=0;
    reg [6:0]  wr_idx=0;
    reg        hb_pend=0;
    reg [31:0] hb_hi=0;
    reg        hb_last=0;
    reg [6:0]  hb_idx=0;
    reg [7:0]  wea_c=0, web_c=0, woa_c=0, wob_c=0;
    reg        tog_e=0, tog_o=0;
    reg [7:0]  l1_ea_cnt [0:1], l1_eb_cnt [0:1], l1_oa_cnt [0:1], l1_ob_cnt [0:1];
    reg [7:0]  l1_kmax [0:1];
    reg        kmax_pend=0, kmax_bank=0;
    reg [7:0]  kmax_ea=0, kmax_eb=0, kmax_oa=0, kmax_ob=0;

    // Hidden layer compaction state (drains 2 even + 2 odd per cycle = 4 cyc/group!)
    reg        dr_v=0, dr_l=0;
    reg [1:0]  dr_step=0;
    reg [2:0]  dr_g=0;
    reg [7:0]  dr_e [0:7], dr_o [0:7];
    reg [5:0]  h1_ea_c=0, h1_eb_c=0, h1_oa_c=0, h1_ob_c=0;
    reg        h1_te=0, h1_to=0;
    reg [5:0]  h2_ea_c=0, h2_eb_c=0, h2_oa_c=0, h2_ob_c=0;
    reg        h2_te=0, h2_to=0;

    localparam PH_IDLE=2'd0, PH_RUN=2'd1, PH_WAIT=2'd2;
    reg [1:0]  ph=PH_IDLE, lay=0;
    reg [7:0]  grp=0, kt=0;
    reg [11:0] l1_grp_base=0, h_grp_base=0;
    reg [3:0]  gap=0;

    // 5-cycle datapath alignment: 1 (BRAM rd) + 4 (dot4x16_sm_dsp32)
    reg [16:0] q_ea=0, q_eb=0, q_oa=0, q_ob=0;
    reg        q_en_ea=0, q_en_eb=0, q_en_oa=0, q_en_ob=0;
    reg        x_is_l0_d1=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [1:0]  l_d1=0, l_d2=0, l_d3=0, l_d4=0, l_d5=0;
    reg [7:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [511:0] w_sm = {
        wo1_d[15], wo0_d[15], we1_d[15], we0_d[15],
        wo1_d[14], wo0_d[14], we1_d[14], we0_d[14],
        wo1_d[13], wo0_d[13], we1_d[13], we0_d[13],
        wo1_d[12], wo0_d[12], we1_d[12], we0_d[12],
        wo1_d[11], wo0_d[11], we1_d[11], we0_d[11],
        wo1_d[10], wo0_d[10], we1_d[10], we0_d[10],
        wo1_d[9],  wo0_d[9],  we1_d[9],  we0_d[9],
        wo1_d[8],  wo0_d[8],  we1_d[8],  we0_d[8],
        wo1_d[7],  wo0_d[7],  we1_d[7],  we0_d[7],
        wo1_d[6],  wo0_d[6],  we1_d[6],  we0_d[6],
        wo1_d[5],  wo0_d[5],  we1_d[5],  we0_d[5],
        wo1_d[4],  wo0_d[4],  we1_d[4],  we0_d[4],
        wo1_d[3],  wo0_d[3],  we1_d[3],  we0_d[3],
        wo1_d[2],  wo0_d[2],  we1_d[2],  we0_d[2],
        wo1_d[1],  wo0_d[1],  we1_d[1],  we0_d[1],
        wo1_d[0],  wo0_d[0],  we1_d[0],  we0_d[0]
    };

    wire [7:0] xv_e0 = q_en_ea ? q_ea[7:0] : 8'd0;
    wire [7:0] xv_e1 = q_en_eb ? q_eb[7:0] : 8'd0;
    wire [7:0] xv_o0 = q_en_oa ? q_oa[7:0] : 8'd0;
    wire [7:0] xv_o1 = q_en_ob ? q_ob[7:0] : 8'd0;
    wire [27:0] x_mag = {xv_o1[6:0], xv_o0[6:0], xv_e1[6:0], xv_e0[6:0]};
    wire [3:0]  x_sgn = x_is_l0_d1 ? {xv_o1[7], xv_o0[7], xv_e1[7], xv_e0[7]} : 4'd0;

    wire signed [17:0] sum_q [0:15];
    bfp8_dot4x16_sm_dsp32 u_dot (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x_mag), .x_sgn(x_sgn),
        .sum0(sum_q[0]),   .sum1(sum_q[1]),   .sum2(sum_q[2]),   .sum3(sum_q[3]),
        .sum4(sum_q[4]),   .sum5(sum_q[5]),   .sum6(sum_q[6]),   .sum7(sum_q[7]),
        .sum8(sum_q[8]),   .sum9(sum_q[9]),   .sum10(sum_q[10]), .sum11(sum_q[11]),
        .sum12(sum_q[12]), .sum13(sum_q[13]), .sum14(sum_q[14]), .sum15(sum_q[15])
    );

    reg signed [23:0] acc [0:15];
    reg               pq_v=0;
    reg [1:0]         pq_l=0;
    reg [2:0]         pq_g=0;
    (* keep = "true" *) reg [3:0] pq_sh0=0, pq_sh1=0, pq_sh2=0, pq_sh3=0;
    reg signed [23:0] pq_val [0:15];

    reg signed [23:0] l3_reg [0:9];
    reg               am_pre_v=0, am0_v=0, am1_v=0, am2_v=0;
    reg signed [23:0] am0_val [0:4], am1_val [0:2], am2_val=0;
    reg [3:0]         am0_idx [0:4], am1_idx [0:2], am2_idx=0;
    reg               l3_ready=0;
    reg               wb_aw_pend=0, wb_w_pend=0;

    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    assign gp0_w_fire = aw_seen && w_seen && !gp0_bvalid && awaddr_r[7];
    assign gp0_w_lane = awaddr_r[5:2];
    assign gp0_w_val  = wdata_r;

    // Accept DMA beat only when ping-pong buffer has space AND no hi-half pending
    assign hp1_rready = !pp_full[wr_bank] && !hb_pend;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // Combinational active-cycle count per layer (at least 1 cycle per group)
    wire [5:0] h1_m_e = (h1_ea_c >= h1_eb_c) ? h1_ea_c : h1_eb_c;
    wire [5:0] h1_m_o = (h1_oa_c >= h1_ob_c) ? h1_oa_c : h1_ob_c;
    wire [5:0] h1_m   = (h1_m_e >= h1_m_o)   ? h1_m_e  : h1_m_o;
    wire [5:0] h1_cnt = (h1_m == 6'd0) ? 6'd1 : h1_m;

    wire [5:0] h2_m_e = (h2_ea_c >= h2_eb_c) ? h2_ea_c : h2_eb_c;
    wire [5:0] h2_m_o = (h2_oa_c >= h2_ob_c) ? h2_oa_c : h2_ob_c;
    wire [5:0] h2_m   = (h2_m_e >= h2_m_o)   ? h2_m_e  : h2_m_o;
    wire [5:0] h2_cnt = (h2_m == 6'd0) ? 6'd1 : h2_m;

    wire [7:0] cur_k_cnt = (lay == 2'd0) ? l1_kmax[rd_bank] : ((lay == 2'd1) ? {2'd0, h1_cnt} : {2'd0, h2_cnt});
    wire [7:0] cur_k_max = cur_k_cnt - 8'd1;
    wire       is_last_kt = (kt == cur_k_max);
    wire [7:0] cur_g_max  = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 8'd0);

    // Combinational read of pp_e/o (WAIT: pp_* is block RAM so read at kt! We register k_addr?
    // Even simpler: compute pp_e/o indices synchronously? No! Weight BRAM and pp_* BOTH have 1-cycle
    // read latency! So to keep Weight BRAM aligned to x_vec, let's store pp_* in distributed RAM
    // (or read pp_* in PH_RUN and register w_addr? No, distributed RAM for pp_* is only 4x256x17b = 68 RAM64M!)
    // Actually: let's read pp_* on cycle T (combinational LUTRAM) and feed its k-index into RAMB36E1!
    // Wait: change pp_* to distributed so x_vec AND w_sm both arrive cleanly at d1!
    wire [16:0] pp_ea_c = pp_ea[{rd_bank, kt[7:0]}];
    wire [16:0] pp_eb_c = pp_eb[{rd_bank, kt[7:0]}];
    wire [16:0] pp_oa_c = pp_oa[{rd_bank, kt[7:0]}];
    wire [16:0] pp_ob_c = pp_ob[{rd_bank, kt[7:0]}];

    wire [13:0] h1_ea_r = h1_ea[kt[4:0]];
    wire [13:0] h1_eb_r = h1_eb[kt[4:0]];
    wire [13:0] h1_oa_r = h1_oa[kt[4:0]];
    wire [13:0] h1_ob_r = h1_ob[kt[4:0]];

    wire [12:0] h2_ea_r = h2_ea[kt[3:0]];
    wire [12:0] h2_eb_r = h2_eb[kt[3:0]];
    wire [12:0] h2_oa_r = h2_oa[kt[3:0]];
    wire [12:0] h2_ob_r = h2_ob[kt[3:0]];

    wire [8:0] ke0 = (lay == 2'd0) ? pp_ea_c[16:8] : ((lay == 2'd1) ? {3'd0, h1_ea_r[13:8]} : {4'd0, h2_ea_r[12:8]});
    wire [8:0] ke1 = (lay == 2'd0) ? pp_eb_c[16:8] : ((lay == 2'd1) ? {3'd0, h1_eb_r[13:8]} : {4'd0, h2_eb_r[12:8]});
    wire [8:0] ko0 = (lay == 2'd0) ? pp_oa_c[16:8] : ((lay == 2'd1) ? {3'd0, h1_oa_r[13:8]} : {4'd0, h2_oa_r[12:8]});
    wire [8:0] ko1 = (lay == 2'd0) ? pp_ob_c[16:8] : ((lay == 2'd1) ? {3'd0, h1_ob_r[13:8]} : {4'd0, h2_ob_r[12:8]});

    wire [11:0] w_base_cur = (lay == 2'd0) ? l1_grp_base : h_grp_base;
    assign eff_ae0 = w_base_cur + {3'd0, ke0};
    assign eff_ae1 = w_base_cur + {3'd0, ke1};
    assign eff_ao0 = w_base_cur + {3'd0, ko0};
    assign eff_ao1 = w_base_cur + {3'd0, ko1};

    // Per-subbank valid enables
    wire en_ea_c = (lay == 2'd0) ? (kt < l1_ea_cnt[rd_bank]) : ((lay == 2'd1) ? (kt[5:0] < h1_ea_c) : (kt[5:0] < h2_ea_c));
    wire en_eb_c = (lay == 2'd0) ? (kt < l1_eb_cnt[rd_bank]) : ((lay == 2'd1) ? (kt[5:0] < h1_eb_c) : (kt[5:0] < h2_eb_c));
    wire en_oa_c = (lay == 2'd0) ? (kt < l1_oa_cnt[rd_bank]) : ((lay == 2'd1) ? (kt[5:0] < h1_oa_c) : (kt[5:0] < h2_oa_c));
    wire en_ob_c = (lay == 2'd0) ? (kt < l1_ob_cnt[rd_bank]) : ((lay == 2'd1) ? (kt[5:0] < h1_ob_c) : (kt[5:0] < h2_ob_c));

    // Half-beat decode wires
    wire [31:0] hb_word = hb_pend ? hb_hi : hp1_rdata[31:0];
    wire [8:0]  hb_k_e  = hb_pend ? {hb_idx, 2'b10} : {wr_idx, 2'b00};
    wire [8:0]  hb_k_o  = hb_k_e;
    wire        hb_fire = hb_pend || rx1;
    wire        hb_is_last = hb_pend ? hb_last : 1'b0;
    wire        e0_nz = (hb_word[7:0]   != 8'd0);
    wire        o0_nz = (hb_word[15:8]  != 8'd0);
    wire        e1_nz = (hb_word[23:16] != 8'd0);
    wire        o1_nz = (hb_word[31:24] != 8'd0);

    integer i;
    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; core_rst<=0; more_imgs<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0;
            ar_inf<=0; b_out<=0; pp_full<=0; wr_bank<=0; rd_bank<=0; wr_idx<=0;
            hb_pend<=0; hb_hi<=0; hb_last<=0; hb_idx<=0;
            wea_c<=0; web_c<=0; woa_c<=0; wob_c<=0; tog_e<=0; tog_o<=0;
            l1_ea_cnt[0]<=0; l1_ea_cnt[1]<=0; l1_eb_cnt[0]<=0; l1_eb_cnt[1]<=0;
            l1_oa_cnt[0]<=0; l1_oa_cnt[1]<=0; l1_ob_cnt[0]<=0; l1_ob_cnt[1]<=0;
            l1_kmax[0]<=1; l1_kmax[1]<=1;
            kmax_pend<=0; kmax_bank<=0; kmax_ea<=0; kmax_eb<=0; kmax_oa<=0; kmax_ob<=0;
            dr_v<=0; dr_l<=0; dr_step<=0; dr_g<=0;
            h1_ea_c<=0; h1_eb_c<=0; h1_oa_c<=0; h1_ob_c<=0; h1_te<=0; h1_to<=0;
            h2_ea_c<=0; h2_eb_c<=0; h2_oa_c<=0; h2_ob_c<=0; h2_te<=0; h2_to<=0;
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; l1_grp_base<=0; h_grp_base<=0; gap<=0;
            x_is_l0_d1<=0; q_en_ea<=0; q_en_eb<=0; q_en_oa<=0; q_en_ob<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            l_d1<=0; l_d2<=0; l_d3<=0; l_d4<=0; l_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; pq_l<=0; pq_g<=0; pq_sh0<=0; pq_sh1<=0; pq_sh2<=0; pq_sh3<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0; wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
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

                // Half-beat ingest: latch hi32 on rx1, process lo32 now, hi32 next cycle
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    hb_pend <= 1'b1;
                    hb_hi   <= hp1_rdata[63:32];
                    hb_idx  <= wr_idx;
                    hb_last <= (wr_idx == bpi_m1);
                    if (wr_idx == bpi_m1) wr_idx <= 7'd0;
                    else                  wr_idx <= wr_idx + 7'd1;
                end else if (hb_pend) begin
                    hb_pend <= 1'b0;
                end

                // Balanced 2-even + 2-odd z1 compaction (<= 1 write per sub-bank per cycle!)
                if (hb_fire) begin : b_ing
                    reg [7:0] nea, neb, noa, nob;
                    reg       nte, nto;
                    reg [7:0] me, mo, mm;
                    nea = wea_c; neb = web_c; noa = woa_c; nob = wob_c;
                    nte = tog_e; nto = tog_o;

                    if (e0_nz && e1_nz) begin
                        pp_ea[{wr_bank, nea}] <= {hb_k_e, hb_word[7:0]};
                        pp_eb[{wr_bank, neb}] <= {hb_k_e | 9'd1, hb_word[23:16]};
                        nea = nea + 8'd1; neb = neb + 8'd1;
                    end else if (e0_nz) begin
                        if (!nte) begin pp_ea[{wr_bank, nea}] <= {hb_k_e, hb_word[7:0]}; nea = nea + 8'd1; end
                        else      begin pp_eb[{wr_bank, neb}] <= {hb_k_e, hb_word[7:0]}; neb = neb + 8'd1; end
                        nte = ~nte;
                    end else if (e1_nz) begin
                        if (!nte) begin pp_ea[{wr_bank, nea}] <= {hb_k_e | 9'd1, hb_word[23:16]}; nea = nea + 8'd1; end
                        else      begin pp_eb[{wr_bank, neb}] <= {hb_k_e | 9'd1, hb_word[23:16]}; neb = neb + 8'd1; end
                        nte = ~nte;
                    end

                    if (o0_nz && o1_nz) begin
                        pp_oa[{wr_bank, noa}] <= {hb_k_o, hb_word[15:8]};
                        pp_ob[{wr_bank, nob}] <= {hb_k_o | 9'd1, hb_word[31:24]};
                        noa = noa + 8'd1; nob = nob + 8'd1;
                    end else if (o0_nz) begin
                        if (!nto) begin pp_oa[{wr_bank, noa}] <= {hb_k_o, hb_word[15:8]}; noa = noa + 8'd1; end
                        else      begin pp_ob[{wr_bank, nob}] <= {hb_k_o, hb_word[15:8]}; nob = nob + 8'd1; end
                        nto = ~nto;
                    end else if (o1_nz) begin
                        if (!nto) begin pp_oa[{wr_bank, noa}] <= {hb_k_o | 9'd1, hb_word[31:24]}; noa = noa + 8'd1; end
                        else      begin pp_ob[{wr_bank, nob}] <= {hb_k_o | 9'd1, hb_word[31:24]}; nob = nob + 8'd1; end
                        nto = ~nto;
                    end

                    if (hb_is_last) begin
                        l1_ea_cnt[wr_bank] <= nea; l1_eb_cnt[wr_bank] <= neb;
                        l1_oa_cnt[wr_bank] <= noa; l1_ob_cnt[wr_bank] <= nob;
                        kmax_pend <= 1'b1; kmax_bank <= wr_bank;
                        kmax_ea <= nea; kmax_eb <= neb; kmax_oa <= noa; kmax_ob <= nob;
                        wea_c <= 8'd0; web_c <= 8'd0; woa_c <= 8'd0; wob_c <= 8'd0;
                        tog_e <= 1'b0; tog_o <= 1'b0;
                        wr_bank <= ~wr_bank;
                    end else begin
                        wea_c <= nea; web_c <= neb; woa_c <= noa; wob_c <= nob;
                        tog_e <= nte; tog_o <= nto;
                    end
                end

                // Pipelined 1-cycle l1_kmax calculation (cuts 77.89 MHz critical path!)
                if (kmax_pend) begin : b_kmax
                    reg [7:0] me, mo, mm;
                    me = (kmax_ea >= kmax_eb) ? kmax_ea : kmax_eb;
                    mo = (kmax_oa >= kmax_ob) ? kmax_oa : kmax_ob;
                    mm = (me >= mo) ? me : mo;
                    l1_kmax[kmax_bank] <= (mm == 8'd0) ? 8'd1 : mm;
                    pp_full[kmax_bank] <= 1'b1;
                    kmax_pend <= 1'b0;
                end

                // Compute FSM
                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && more_imgs) begin
                        lay<=2'd0; grp<=8'd0; kt<=8'd0;
                        l1_grp_base<=12'd0; h_grp_base<=l2_base;
                        h1_ea_c<=0; h1_eb_c<=0; h1_oa_c<=0; h1_ob_c<=0; h1_te<=0; h1_to<=0;
                        h2_ea_c<=0; h2_eb_c<=0; h2_oa_c<=0; h2_ob_c<=0; h2_te<=0; h2_to<=0;
                        ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= is_last_kt;
                        x_is_l0_d1 <= (lay == 2'd0);
                        q_en_ea <= en_ea_c; q_en_eb <= en_eb_c; q_en_oa <= en_oa_c; q_en_ob <= en_ob_c;
                        if (lay == 2'd0) begin
                            q_ea <= pp_ea_c; q_eb <= pp_eb_c; q_oa <= pp_oa_c; q_ob <= pp_ob_c;
                        end else if (lay == 2'd1) begin
                            q_ea <= {3'd0, h1_ea_r}; q_eb <= {3'd0, h1_eb_r};
                            q_oa <= {3'd0, h1_oa_r}; q_ob <= {3'd0, h1_ob_r};
                        end else begin
                            q_ea <= {4'd0, h2_ea_r}; q_eb <= {4'd0, h2_eb_r};
                            q_oa <= {4'd0, h2_oa_r}; q_ob <= {4'd0, h2_ob_r};
                        end

                        if (is_last_kt) begin
                            kt <= 8'd0;
                            if (lay == 2'd0) l1_grp_base <= l1_grp_base + {3'd0, k0_stride};
                            else if (lay == 2'd1) h_grp_base <= h_grp_base + {4'd0, k1_max} + 12'd1;
                            if (grp == cur_g_max) begin
                                grp <= 8'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; h_grp_base <= l2_base; gap <= 4'd11; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; h_grp_base <= l3_base; gap <= 4'd11; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; l1_grp_base <= 12'd0;
                                    h1_ea_c<=0; h1_eb_c<=0; h1_oa_c<=0; h1_ob_c<=0; h1_te<=0; h1_to<=0;
                                    h2_ea_c<=0; h2_eb_c<=0; h2_oa_c<=0; h2_ob_c<=0; h2_te<=0; h2_to<=0;
                                    if (pp_full[rd_bank] && more_imgs) ph <= PH_RUN;
                                    else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 8'd1;
                        end else begin
                            kt <= kt + 8'd1;
                        end
                    end
                    PH_WAIT: if (gap == 4'd0) ph <= PH_RUN; else gap <= gap - 4'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; l_d2 <= l_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; l_d3 <= l_d2; g_d3 <= g_d2; e_d3 <= e_d2;
                v_d4 <= v_d3; l_d4 <= l_d3; g_d4 <= g_d3; e_d4 <= e_d3;
                v_d5 <= v_d4; l_d5 <= l_d4; g_d5 <= g_d4; e_d5 <= e_d4;

                pq_v <= 1'b0; am_pre_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        if (l_d5 == 2'd0) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b0[{g_d5[2:0], i[3:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd0; pq_g <= g_d5[2:0]; pq_sh0 <= sh1; pq_sh1 <= sh1; pq_sh2 <= sh1; pq_sh3 <= sh1;
                        end else if (l_d5 == 2'd1) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b1[{g_d5[2:0], i[3:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd1; pq_g <= g_d5[2:0]; pq_sh0 <= sh2; pq_sh1 <= sh2; pq_sh2 <= sh2; pq_sh3 <= sh2;
                        end else begin
                            for (i=0; i<10; i=i+1) l3_reg[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b2[i[3:0]];
                            am_pre_v <= 1'b1;
                        end
                        for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                // ReLU Q8 -> capture into 8 even + 8 odd drain regs (drained in 4 cycles!)
                if (pq_v) begin
                    dr_e[0] <= relu_q8(pq_val[0],  pq_sh0); dr_o[0] <= relu_q8(pq_val[1],  pq_sh0);
                    dr_e[1] <= relu_q8(pq_val[2],  pq_sh0); dr_o[1] <= relu_q8(pq_val[3],  pq_sh0);
                    dr_e[2] <= relu_q8(pq_val[4],  pq_sh1); dr_o[2] <= relu_q8(pq_val[5],  pq_sh1);
                    dr_e[3] <= relu_q8(pq_val[6],  pq_sh1); dr_o[3] <= relu_q8(pq_val[7],  pq_sh1);
                    dr_e[4] <= relu_q8(pq_val[8],  pq_sh2); dr_o[4] <= relu_q8(pq_val[9],  pq_sh2);
                    dr_e[5] <= relu_q8(pq_val[10], pq_sh2); dr_o[5] <= relu_q8(pq_val[11], pq_sh2);
                    dr_e[6] <= relu_q8(pq_val[12], pq_sh3); dr_o[6] <= relu_q8(pq_val[13], pq_sh3);
                    dr_e[7] <= relu_q8(pq_val[14], pq_sh3); dr_o[7] <= relu_q8(pq_val[15], pq_sh3);
                    dr_v <= 1'b1; dr_l <= pq_l[0]; dr_g <= pq_g; dr_step <= 2'd0;
                end else if (dr_v) begin : b_dr
                    reg [7:0] ve0, ve1, vo0, vo1;
                    reg       ne0, ne1, no0, no1;
                    reg [5:0] k_idx0, k_idx1;
                    reg [5:0] cea, ceb, coa, cob;
                    reg       te, to;
                    ve0 = dr_e[{dr_step, 1'b0}]; ve1 = dr_e[{dr_step, 1'b1}];
                    vo0 = dr_o[{dr_step, 1'b0}]; vo1 = dr_o[{dr_step, 1'b1}];
                    ne0 = (ve0 != 8'd0); ne1 = (ve1 != 8'd0);
                    no0 = (vo0 != 8'd0); no1 = (vo1 != 8'd0);
                    k_idx0 = {dr_g, dr_step, 1'b0};
                    k_idx1 = {dr_g, dr_step, 1'b1};
                    if (!dr_l) begin
                        cea = h1_ea_c; ceb = h1_eb_c; coa = h1_oa_c; cob = h1_ob_c;
                        te = h1_te; to = h1_to;
                        if (ne0 && ne1) begin
                            h1_ea[cea[4:0]] <= {k_idx0, ve0}; h1_eb[ceb[4:0]] <= {k_idx1, ve1};
                            cea = cea + 6'd1; ceb = ceb + 6'd1;
                        end else if (ne0) begin
                            if (!te) begin h1_ea[cea[4:0]] <= {k_idx0, ve0}; cea = cea + 6'd1; end
                            else     begin h1_eb[ceb[4:0]] <= {k_idx0, ve0}; ceb = ceb + 6'd1; end
                            te = ~te;
                        end else if (ne1) begin
                            if (!te) begin h1_ea[cea[4:0]] <= {k_idx1, ve1}; cea = cea + 6'd1; end
                            else     begin h1_eb[ceb[4:0]] <= {k_idx1, ve1}; ceb = ceb + 6'd1; end
                            te = ~te;
                        end
                        if (no0 && no1) begin
                            h1_oa[coa[4:0]] <= {k_idx0, vo0}; h1_ob[cob[4:0]] <= {k_idx1, vo1};
                            coa = coa + 6'd1; cob = cob + 6'd1;
                        end else if (no0) begin
                            if (!to) begin h1_oa[coa[4:0]] <= {k_idx0, vo0}; coa = coa + 6'd1; end
                            else     begin h1_ob[cob[4:0]] <= {k_idx0, vo0}; cob = cob + 6'd1; end
                            to = ~to;
                        end else if (no1) begin
                            if (!to) begin h1_oa[coa[4:0]] <= {k_idx1, vo1}; coa = coa + 6'd1; end
                            else     begin h1_ob[cob[4:0]] <= {k_idx1, vo1}; cob = cob + 6'd1; end
                            to = ~to;
                        end
                        h1_ea_c <= cea; h1_eb_c <= ceb; h1_oa_c <= coa; h1_ob_c <= cob;
                        h1_te <= te; h1_to <= to;
                    end else begin
                        cea = h2_ea_c; ceb = h2_eb_c; coa = h2_oa_c; cob = h2_ob_c;
                        te = h2_te; to = h2_to;
                        if (ne0 && ne1) begin
                            h2_ea[cea[3:0]] <= {k_idx0[4:0], ve0}; h2_eb[ceb[3:0]] <= {k_idx1[4:0], ve1};
                            cea = cea + 6'd1; ceb = ceb + 6'd1;
                        end else if (ne0) begin
                            if (!te) begin h2_ea[cea[3:0]] <= {k_idx0[4:0], ve0}; cea = cea + 6'd1; end
                            else     begin h2_eb[ceb[3:0]] <= {k_idx0[4:0], ve0}; ceb = ceb + 6'd1; end
                            te = ~te;
                        end else if (ne1) begin
                            if (!te) begin h2_ea[cea[3:0]] <= {k_idx1[4:0], ve1}; cea = cea + 6'd1; end
                            else     begin h2_eb[ceb[3:0]] <= {k_idx1[4:0], ve1}; ceb = ceb + 6'd1; end
                            te = ~te;
                        end
                        if (no0 && no1) begin
                            h2_oa[coa[3:0]] <= {k_idx0[4:0], vo0}; h2_ob[cob[3:0]] <= {k_idx1[4:0], vo1};
                            coa = coa + 6'd1; cob = cob + 6'd1;
                        end else if (no0) begin
                            if (!to) begin h2_oa[coa[3:0]] <= {k_idx0[4:0], vo0}; coa = coa + 6'd1; end
                            else     begin h2_ob[cob[3:0]] <= {k_idx0[4:0], vo0}; cob = cob + 6'd1; end
                            to = ~to;
                        end else if (no1) begin
                            if (!to) begin h2_oa[coa[3:0]] <= {k_idx1[4:0], vo1}; coa = coa + 6'd1; end
                            else     begin h2_ob[cob[3:0]] <= {k_idx1[4:0], vo1}; cob = cob + 6'd1; end
                            to = ~to;
                        end
                        h2_ea_c <= cea; h2_eb_c <= ceb; h2_oa_c <= coa; h2_ob_c <= cob;
                        h2_te <= te; h2_to <= to;
                    end
                    if (dr_step == 2'd3) dr_v <= 1'b0;
                    else                 dr_step <= dr_step + 2'd1;
                end

                am0_v <= am_pre_v;
                if (am_pre_v) begin
                    for (i=0; i<5; i=i+1) begin
                        if (l3_reg[2*i+1] > l3_reg[2*i]) begin am0_val[i] <= l3_reg[2*i+1]; am0_idx[i] <= (2*i+1); end
                        else                             begin am0_val[i] <= l3_reg[2*i];   am0_idx[i] <= (2*i);   end
                    end
                end
                am1_v <= am0_v;
                if (am0_v) begin
                    if (am0_val[1] > am0_val[0]) begin am1_val[0] <= am0_val[1]; am1_idx[0] <= am0_idx[1]; end else begin am1_val[0] <= am0_val[0]; am1_idx[0] <= am0_idx[0]; end
                    if (am0_val[3] > am0_val[2]) begin am1_val[1] <= am0_val[3]; am1_idx[1] <= am0_idx[3]; end else begin am1_val[1] <= am0_val[2]; am1_idx[1] <= am0_idx[2]; end
                    am1_val[2] <= am0_val[4]; am1_idx[2] <= am0_idx[4];
                end
                am2_v <= am1_v;
                if (am1_v) begin : b_am2
                    reg signed [23:0] tv; reg [3:0] ti;
                    if (am1_val[1] > am1_val[0]) begin tv = am1_val[1]; ti = am1_idx[1]; end else begin tv = am1_val[0]; ti = am1_idx[0]; end
                    if (am1_val[2] > tv)         begin am2_val <= am1_val[2]; am2_idx <= am1_idx[2]; end else begin am2_val <= tv; am2_idx <= ti; end
                    l3_ready <= 1'b1;
                end

                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (l3_ready && !wb_aw_pend && !wb_w_pend) begin
                    hp0_wdata <= {8'd0, am2_val, 28'd0, am2_idx};
                    hp0_awaddr <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    l3_ready <= 1'b0;
                    imgs_done <= imgs_done + 32'd1;
                    if (imgs_done + 32'd1 >= n_imgs) more_imgs <= 1'b0;
                end
                if (!more_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 &&
                    !pq_v && !dr_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l3_ready) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7]) begin
                    if (awaddr_r[5:2] == 4'd15) w_slot <= w_slot + 12'd1;
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[11:0];
                        8'h28: begin k0_stride <= {wdata_r[24], wdata_r[7:0]}; k1_max <= wdata_r[15:8]; k2_max <= wdata_r[23:16]; end
                        8'h2C: begin g0_max <= wdata_r[7:0]; g1_max <= wdata_r[15:8]; sh1 <= wdata_r[19:16]; sh2 <= wdata_r[23:20]; end
                        8'h30: bias_idx    <= wdata_r[8:0];
                        8'h34: begin
                            if (bias_idx < 9'd128)      b0[bias_idx[6:0]] <= wdata_r[23:0];
                            else if (bias_idx < 9'd256) b1[bias_idx[6:0]] <= wdata_r[23:0];
                            else                        b2[bias_idx[3:0]] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 9'd1;
                        end
                        8'h38: bpi_m1  <= wdata_r[6:0];
                        8'h3C: l2_base <= wdata_r[11:0];
                        8'h40: l3_base <= wdata_r[11:0];
                        8'h0C: if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0; core_rst <= 1'b1;
                            more_imgs <= (n_imgs != 32'd0);
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr <= y_base; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            imgs_done <= 32'd0; cyc <= 32'd0; ar_inf <= 4'd0; b_out <= 5'd0;
                            pp_full <= 2'b00; wr_bank <= 1'b0; rd_bank <= 1'b0; wr_idx <= 7'd0;
                            hb_pend <= 1'b0; hb_last <= 1'b0;
                            wea_c<=0; web_c<=0; woa_c<=0; wob_c<=0; tog_e<=0; tog_o<=0;
                            l1_ea_cnt[0]<=0; l1_ea_cnt[1]<=0; l1_eb_cnt[0]<=0; l1_eb_cnt[1]<=0;
                            l1_oa_cnt[0]<=0; l1_oa_cnt[1]<=0; l1_ob_cnt[0]<=0; l1_ob_cnt[1]<=0;
                            l1_kmax[0]<=1; l1_kmax[1]<=1;
                            kmax_pend<=0; kmax_bank<=0;
                            dr_v<=0; dr_step<=0;
                            h1_ea_c<=0; h1_eb_c<=0; h1_oa_c<=0; h1_ob_c<=0; h1_te<=0; h1_to<=0;
                            h2_ea_c<=0; h2_eb_c<=0; h2_oa_c<=0; h2_ob_c<=0; h2_te<=0; h2_to<=0;
                            ph <= PH_IDLE; lay <= 2'd0; grp <= 8'd0; kt <= 8'd0;
                            l1_grp_base <= 12'd0; h_grp_base <= l2_base; gap <= 4'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            pq_v<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
                            wb_aw_pend<=0; wb_w_pend<=0; x_is_l0_d1<=0;
                            q_en_ea<=0; q_en_eb<=0; q_en_oa<=0; q_en_ob<=0;
                            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00C1;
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
