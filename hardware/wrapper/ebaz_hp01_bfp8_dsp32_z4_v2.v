`default_nettype none
// Reprogrammable BFP8 4-pixel Zero-Tile Skip (z4) 3-Layer MLP Overlay
// Design ID: 32'hEBA2_00B9
//   - 16 lanes x 4 k = 64 MAC/cyc = 128 OP/cyc using 32x bf16_mul_2lane_dsp (32 DSP48E1!)
//   - EXACT 4-pixel zero-tile skip (z4) on L1 via split even/odd single-port compact buffers
//     -> 72.6% skipped on MNIST (vs 61.3% for z8 -> 1.41x fewer L1 cycles!)
//   - Single-group L3 (all 10 output logits computed in ONE pass!)
//   - 32 RAMB36E1 = 128 KiB (2048 lines x 64 B/line = 131,072 BF16-mantissa params!)
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00B9
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * beats_per_img)
//   0x24 (W): w_slot (0..2047)
//   0x28 (W): {8'd0, k2_max[7:0], k1_max[7:0], k0_stride[7:0]}
//             k0_stride = K0/4 (4-pixel tiles per L1 group)
//             k1_max = H1/4 - 1, k2_max = H2/4 - 1
//   0x2C (W): {8'd0, sh2[3:0], sh1[3:0], g1_max[7:0], g0_max[7:0]}
//             g0_max = H1/16 - 1, g1_max = H2/16 - 1
//   0x30 (W): bias_idx   0x34 (W): bias_data (24-bit signed, auto-inc)
//   0x38 (W): bpi_m1 (K0/8 - 1)   0x3C (W): l2_base
//   0x40..0x7C (W): 16 x 32-bit weight words (16 lanes x 4 x sm8); 0x7C auto-inc w_slot!
module ebaz_hp01_bfp8_dsp32_z4_v2 (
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
    // Weight BRAM: 16 x (2048 x 32-bit) = 32 RAMB36E1 = 128 KiB
    // -------------------------------------------------------------------------
    (* ram_style = "block" *) reg [31:0] w0  [0:2047], w1  [0:2047], w2  [0:2047], w3  [0:2047];
    (* ram_style = "block" *) reg [31:0] w4  [0:2047], w5  [0:2047], w6  [0:2047], w7  [0:2047];
    (* ram_style = "block" *) reg [31:0] w8  [0:2047], w9  [0:2047], w10 [0:2047], w11 [0:2047];
    (* ram_style = "block" *) reg [31:0] w12 [0:2047], w13 [0:2047], w14 [0:2047], w15 [0:2047];

    // Split even/odd 4-pixel (32-bit) zero-skip ping-pong buffers (2 RAMB18E1!)
    (* ram_style = "block" *) reg [31:0] x_pp_l [0:255];
    (* ram_style = "block" *) reg [31:0] x_pp_h [0:255];
    (* ram_style = "distributed" *) reg [6:0] k_pp_l [0:255];
    (* ram_style = "distributed" *) reg [6:0] k_pp_h [0:255];

    // Hidden activations: 128 x uint8 = 32 x 32-bit words (4 elements each!)
    (* ram_style = "distributed" *) reg [31:0] h1_vec [0:31];
    (* ram_style = "distributed" *) reg [31:0] h2_vec [0:31];

    // Biases (24-bit signed)
    (* ram_style = "distributed" *) reg signed [23:0] b0 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b1 [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b2 [0:15];

    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [10:0] w_slot=0;
    reg [8:0]  k0_stride=9'd196;
    reg [7:0]  k1_max=8'd31, k2_max=8'd15;
    reg [7:0]  g0_max=8'd7, g1_max=8'd3;
    reg [3:0]  sh1=4'd9, sh2=4'd9;
    reg [8:0]  bias_idx=0;
    reg [6:0]  bpi_m1=7'd97;

    reg        busy=0, done=0, err=0, core_rst=0, more_imgs=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;
    reg [1:0]  pp_full=0;
    reg        wr_bank=0, rd_bank=0;
    reg [6:0]  wr_idx=0;
    reg [7:0]  nz_wr_l=0, nz_wr_h=0;
    reg [7:0]  nz_cnt_l [0:1], nz_cnt_h [0:1];

    localparam PH_IDLE=2'd0, PH_RUN=2'd1, PH_WAIT=2'd2;
    reg [1:0]  ph=PH_IDLE, lay=0;
    reg        l1_half=0; // 0 = even 4-tiles (x_pp_l), 1 = odd 4-tiles (x_pp_h)
    reg [7:0]  grp=0, kt=0;
    reg [10:0] w_addr=0, l1_grp_base=0, l2_base=0;
    reg [2:0]  gap=0;

    // 5-cycle datapath alignment: 1 (BRAM rd) + 4 (dot4x16_sm_dsp32)
    reg [31:0] wrd [0:15];
    reg [31:0] x_pp_ql, x_pp_qh, x_h_q;
    reg        x_is_l0_d1=0, x_half_d1=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [1:0]  l_d1=0, l_d2=0, l_d3=0, l_d4=0, l_d5=0;
    reg [7:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [511:0] w_sm = {
        wrd[15], wrd[14], wrd[13], wrd[12], wrd[11], wrd[10], wrd[9],  wrd[8],
        wrd[7],  wrd[6],  wrd[5],  wrd[4],  wrd[3],  wrd[2],  wrd[1],  wrd[0]
    };
    wire [31:0] x_l0  = x_half_d1 ? x_pp_qh : x_pp_ql;
    wire [31:0] x_vec = x_is_l0_d1 ? x_l0 : x_h_q;
    wire [27:0] x_mag = {x_vec[30:24], x_vec[22:16], x_vec[14:8], x_vec[6:0]};
    wire [3:0]  x_sgn = x_is_l0_d1 ? {x_l0[31], x_l0[23], x_l0[15], x_l0[7]} : 4'd0;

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
    reg [7:0]         pq_g=0;
    reg [3:0]         pq_sh_a=0, pq_sh_b=0;
    reg signed [23:0] pq_val [0:15];

    // Single-pass L3 argmax (all 10 logits ready in ONE cycle!)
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

    assign hp1_rready = !pp_full[wr_bank];
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    wire lo_nz = (hp1_rdata[31:0]  != 32'd0);
    wire hi_nz = (hp1_rdata[63:32] != 32'd0);
    wire wr_l_en = rx1 && (lo_nz || (wr_idx == bpi_m1 && nz_wr_l == 8'd0 && nz_wr_h == 8'd0 && !hi_nz));
    wire wr_h_en = rx1 && hi_nz;

    wire [7:0]  l1_cur_cnt = l1_half ? nz_cnt_h[rd_bank] : nz_cnt_l[rd_bank];
    wire [7:0]  l1_k_max   = (l1_cur_cnt == 8'd0) ? 8'd0 : (l1_cur_cnt - 8'd1);
    wire        l1_skip_half = (lay == 2'd0) && (!l1_half) && (nz_cnt_l[rd_bank] == 8'd0);
    wire        l1_has_hi  = (nz_cnt_h[rd_bank] != 8'd0);
    wire        l1_end_grp = (lay == 2'd0) && (kt == l1_k_max) && (l1_half || !l1_has_hi);
    wire        is_last_kt = (lay == 2'd0) ? l1_end_grp : (kt == ((lay == 2'd1) ? k1_max : k2_max));
    wire [7:0]  cur_g_max  = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 8'd0);
    wire [7:0]  l1_tile_k  = l1_half ? {k_pp_h[{rd_bank, kt[6:0]}], 1'b1}
                                     : {k_pp_l[{rd_bank, kt[6:0]}], 1'b0};
    wire [10:0] eff_w_addr = (lay == 2'd0) ? (l1_grp_base + {3'd0, l1_tile_k}) : w_addr;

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
            nz_wr_l<=0; nz_wr_h<=0; nz_cnt_l[0]<=0; nz_cnt_l[1]<=0; nz_cnt_h[0]<=0; nz_cnt_h[1]<=0;
            ph<=PH_IDLE; lay<=0; l1_half<=0; grp<=0; kt<=0; w_addr<=0; l1_grp_base<=0; l2_base<=0; gap<=0;
            x_is_l0_d1<=0; x_half_d1<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            l_d1<=0; l_d2<=0; l_d3<=0; l_d4<=0; l_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; pq_l<=0; pq_g<=0; pq_sh_a<=0; pq_sh_b<=0;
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

                // Independent single-port z4 compaction for even (lo) and odd (hi) 4-pixel tiles!
                if (wr_l_en) begin
                    x_pp_l[{wr_bank, nz_wr_l[6:0]}] <= lo_nz ? hp1_rdata[31:0] : 32'd0;
                    k_pp_l[{wr_bank, nz_wr_l[6:0]}] <= lo_nz ? wr_idx : 7'd0;
                end
                if (wr_h_en) begin
                    x_pp_h[{wr_bank, nz_wr_h[6:0]}] <= hp1_rdata[63:32];
                    k_pp_h[{wr_bank, nz_wr_h[6:0]}] <= wr_idx;
                end
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    if (lo_nz) nz_wr_l <= nz_wr_l + 8'd1;
                    if (hi_nz) nz_wr_h <= nz_wr_h + 8'd1;
                    if (wr_idx == bpi_m1) begin
                        wr_idx <= 7'd0;
                        if (nz_wr_l + (lo_nz ? 8'd1 : 8'd0) == 8'd0 && nz_wr_h + (hi_nz ? 8'd1 : 8'd0) == 8'd0) begin
                            nz_cnt_l[wr_bank] <= 8'd1;
                            nz_cnt_h[wr_bank] <= 8'd0;
                        end else begin
                            nz_cnt_l[wr_bank] <= nz_wr_l + (lo_nz ? 8'd1 : 8'd0);
                            nz_cnt_h[wr_bank] <= nz_wr_h + (hi_nz ? 8'd1 : 8'd0);
                        end
                        nz_wr_l <= 8'd0; nz_wr_h <= 8'd0;
                        pp_full[wr_bank] <= 1'b1;
                        wr_bank <= ~wr_bank;
                    end else wr_idx <= wr_idx + 7'd1;
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && more_imgs) begin
                        lay<=2'd0; grp<=8'd0; kt<=8'd0;
                        l1_half <= (nz_cnt_l[rd_bank] == 8'd0);
                        l1_grp_base<=11'd0; w_addr<=l2_base; ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= is_last_kt;
                        wrd[0]  <= w0[eff_w_addr];  wrd[1]  <= w1[eff_w_addr];
                        wrd[2]  <= w2[eff_w_addr];  wrd[3]  <= w3[eff_w_addr];
                        wrd[4]  <= w4[eff_w_addr];  wrd[5]  <= w5[eff_w_addr];
                        wrd[6]  <= w6[eff_w_addr];  wrd[7]  <= w7[eff_w_addr];
                        wrd[8]  <= w8[eff_w_addr];  wrd[9]  <= w9[eff_w_addr];
                        wrd[10] <= w10[eff_w_addr]; wrd[11] <= w11[eff_w_addr];
                        wrd[12] <= w12[eff_w_addr]; wrd[13] <= w13[eff_w_addr];
                        wrd[14] <= w14[eff_w_addr]; wrd[15] <= w15[eff_w_addr];
                        x_is_l0_d1 <= (lay == 2'd0);
                        x_half_d1  <= l1_half;
                        x_pp_ql <= x_pp_l[{rd_bank, kt[6:0]}];
                        x_pp_qh <= x_pp_h[{rd_bank, kt[6:0]}];
                        if (lay == 2'd1) x_h_q <= h1_vec[kt[4:0]];
                        else             x_h_q <= h2_vec[kt[4:0]];
                        if (lay != 2'd0) w_addr <= w_addr + 11'd1;

                        if (is_last_kt) begin
                            kt <= 8'd0;
                            if (lay == 2'd0) begin
                                l1_half <= (nz_cnt_l[rd_bank] == 8'd0);
                                l1_grp_base <= l1_grp_base + {2'd0, k0_stride};
                            end
                            if (grp == cur_g_max) begin
                                grp <= 8'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; w_addr <= l2_base; gap <= 3'd0; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; gap <= 3'd2; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; l1_grp_base <= 11'd0;
                                    if (pp_full[rd_bank] && more_imgs) begin
                                        l1_half <= (nz_cnt_l[rd_bank] == 8'd0);
                                        ph <= PH_RUN;
                                    end else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 8'd1;
                        end else if (lay == 2'd0 && kt == l1_k_max && !l1_half && l1_has_hi) begin
                            kt <= 8'd0; l1_half <= 1'b1;
                        end else begin
                            kt <= kt + 8'd1;
                        end
                    end
                    PH_WAIT: if (gap == 3'd0) ph <= PH_RUN; else gap <= gap - 3'd1;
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
                            pq_v <= 1'b1; pq_l <= 2'd0; pq_g <= g_d5; pq_sh_a <= sh1; pq_sh_b <= sh1;
                        end else if (l_d5 == 2'd1) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b1[{g_d5[2:0], i[3:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd1; pq_g <= g_d5; pq_sh_a <= sh2; pq_sh_b <= sh2;
                        end else begin
                            for (i=0; i<10; i=i+1) l3_reg[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b2[i[3:0]];
                            am_pre_v <= 1'b1;
                        end
                        for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                if (pq_v) begin : b_enc
                    reg [31:0] p0, p1, p2, p3;
                    p0 = {relu_q8(pq_val[3],  pq_sh_a), relu_q8(pq_val[2],  pq_sh_a), relu_q8(pq_val[1],  pq_sh_a), relu_q8(pq_val[0],  pq_sh_a)};
                    p1 = {relu_q8(pq_val[7],  pq_sh_a), relu_q8(pq_val[6],  pq_sh_a), relu_q8(pq_val[5],  pq_sh_a), relu_q8(pq_val[4],  pq_sh_a)};
                    p2 = {relu_q8(pq_val[11], pq_sh_b), relu_q8(pq_val[10], pq_sh_b), relu_q8(pq_val[9],  pq_sh_b), relu_q8(pq_val[8],  pq_sh_b)};
                    p3 = {relu_q8(pq_val[15], pq_sh_b), relu_q8(pq_val[14], pq_sh_b), relu_q8(pq_val[13], pq_sh_b), relu_q8(pq_val[12], pq_sh_b)};
                    if (pq_l == 2'd0) begin
                        h1_vec[{pq_g[2:0], 2'd0}] <= p0; h1_vec[{pq_g[2:0], 2'd1}] <= p1;
                        h1_vec[{pq_g[2:0], 2'd2}] <= p2; h1_vec[{pq_g[2:0], 2'd3}] <= p3;
                    end else begin
                        h2_vec[{pq_g[2:0], 2'd0}] <= p0; h2_vec[{pq_g[2:0], 2'd1}] <= p1;
                        h2_vec[{pq_g[2:0], 2'd2}] <= p2; h2_vec[{pq_g[2:0], 2'd3}] <= p3;
                    end
                end

                // Single-pass 10-way argmax tree (3 pipeline stages)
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
                    !pq_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l3_ready) begin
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
                        4'd0:  w0[w_slot]  <= wdata_r;  4'd1:  w1[w_slot]  <= wdata_r;
                        4'd2:  w2[w_slot]  <= wdata_r;  4'd3:  w3[w_slot]  <= wdata_r;
                        4'd4:  w4[w_slot]  <= wdata_r;  4'd5:  w5[w_slot]  <= wdata_r;
                        4'd6:  w6[w_slot]  <= wdata_r;  4'd7:  w7[w_slot]  <= wdata_r;
                        4'd8:  w8[w_slot]  <= wdata_r;  4'd9:  w9[w_slot]  <= wdata_r;
                        4'd10: w10[w_slot] <= wdata_r;  4'd11: w11[w_slot] <= wdata_r;
                        4'd12: w12[w_slot] <= wdata_r;  4'd13: w13[w_slot] <= wdata_r;
                        4'd14: w14[w_slot] <= wdata_r;
                        4'd15: begin w15[w_slot] <= wdata_r; w_slot <= w_slot + 11'd1; end
                    endcase
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[10:0];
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
                        8'h3C: l2_base <= wdata_r[10:0];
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
                            nz_wr_l <= 0; nz_wr_h <= 0; nz_cnt_l[0] <= 0; nz_cnt_l[1] <= 0; nz_cnt_h[0] <= 0; nz_cnt_h[1] <= 0;
                            ph <= PH_IDLE; lay <= 2'd0; l1_half <= 1'b0; grp <= 8'd0; kt <= 8'd0;
                            l1_grp_base <= 11'd0; w_addr <= l2_base; gap <= 3'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            pq_v<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
                            wb_aw_pend<=0; wb_w_pend<=0; x_is_l0_d1<=0; x_half_d1<=0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00B9;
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
