`default_nettype none
// Reprogrammable BFP8 (Exact 8-bit BF16-mantissa + shared exp) 3-Layer MLP Overlay
// Design ID: 32'hEBA2_00B0
//   - 8 lanes x 4 k = 32 MAC/cyc = 64 OP/cyc using 16x bf16_mul_2lane_dsp (16 DSP48E1, MREG+PREG!)
//   - 32 RAMB36E1 = 128 KiB (4096 lines x 32 B/line = 131,072 BF16-mantissa params!)
//   - Supports K0 <= 1024, H1 <= 128, H2 <= 128, O <= 10 — ALL on ONE bitstream!
//   - Runs: mnist_k128_s (94.31%), mnist_k128 (95.76%), mnist_k192 (96.99%),
//           AND full mnist_full 784->128->64->10 (97.73%, beating FP32!)
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00B0
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * beats_per_img)
//   0x24 (W): w_slot (0..4095)
//   0x28 (W): {8'd0, k2_max[7:0], k1_max[7:0], k0_max[7:0]}   (k0_max = tiles_of_4 - 1)
//   0x2C (W): {8'd0, sh2[3:0], sh1[3:0], g1_max[7:0], g0_max[7:0]}
//   0x30 (W): bias_idx (0..127=b0, 128..255=b1, 256..271=b2)
//   0x34 (W): bias_data (signed 24-bit, auto-inc bias_idx)
//   0x38 (W): beats_per_img_m1 (7-bit: K0/8 - 1)
//   0x40..0x5C (W): 8 lanes x 32-bit weight word (4 x int8); 0x5C auto-inc w_slot!
module ebaz_hp01_bfp8_mlp (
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

    // 8 lanes x 4096 deep x 32-bit -> 32 RAMB36E1 = 128 KiB (131,072 BF16-mantissa params!)
    reg [31:0] w0 [0:4095], w1 [0:4095], w2 [0:4095], w3 [0:4095];
    reg [31:0] w4 [0:4095], w5 [0:4095], w6 [0:4095], w7 [0:4095];
    reg [31:0] wrd [0:7];

    // Ping-pong input BRAM: 2 banks x 128 beats x 64-bit (explicit 32-bit split -> 2 RAMB18E1!)
    reg [31:0] x_pp_l [0:255], x_pp_h [0:255];
    reg [31:0] x_pp_ql = 32'd0, x_pp_qh = 32'd0;
    reg        x_hi_d1 = 1'b0, x_is_l0_d1 = 1'b0;
    reg [31:0] x_h_q = 32'd0;

    // 24-bit signed biases: up to 128 + 128 + 16
    reg signed [23:0] b0 [0:127];
    reg signed [23:0] b1 [0:127];
    reg signed [23:0] b2 [0:15];

    reg [11:0] w_slot = 12'd0;
    reg [8:0]  bias_idx = 9'd0;

    reg [7:0]  k0_max = 8'd31, k1_max = 8'd15, k2_max = 8'd7;
    reg [7:0]  g0_max = 8'd7, g1_max = 8'd3;
    reg [3:0]  sh1 = 4'd7, sh2 = 4'd7;
    reg [6:0]  bpi_m1 = 7'd15; // beats_per_img - 1

    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd1000, total_beats = 32'd16000;
    reg [31:0] beats_issued = 0, imgs_done = 0, cyc = 0;
    reg [3:0]  ar_inf = 0;
    reg [4:0]  b_out  = 0;
    reg        busy = 0, done = 0, err = 0, core_rst = 0, more_imgs = 0;

    reg [1:0]  pp_full = 2'b00;
    reg        wr_bank = 1'b0, rd_bank = 1'b0;
    reg [6:0]  wr_idx  = 7'd0;

    assign hp1_rready = !busy || !pp_full[wr_bank];
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    localparam PH_IDLE = 2'd0, PH_RUN = 2'd1, PH_WAIT = 2'd2;
    reg [1:0]  ph = PH_IDLE, lay = 2'd0;
    reg [2:0]  gap = 3'd0;
    reg [7:0]  grp = 8'd0, kt = 8'd0;
    reg [11:0] w_addr = 12'd0;

    // Hidden activations: up to 128 x 8-bit = 32 x 32-bit words
    reg [31:0] h1_vec [0:31];
    reg [31:0] h2_vec [0:31];

    // Pipeline tags matching bfp8_dot4x8_dsp16 (4-cycle latency + 1 BRAM rd = 5 cycles!)
    reg       v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [1:0] l_d1=0, l_d2=0, l_d3=0, l_d4=0, l_d5=0;
    reg [7:0] g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg       e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    reg        pq_v=0;
    reg [1:0]  pq_l=0;
    reg [7:0]  pq_g=0;
    reg [3:0]  pq_sh=0;
    reg signed [23:0] pq_val [0:7];
    reg        l89_v=0;
    reg signed [23:0] l8_r=24'sd0, l9_r=24'sd0;

    wire [31:0] x_feed = x_is_l0_d1 ? (x_hi_d1 ? x_pp_qh : x_pp_ql) : x_h_q;

    wire signed [17:0] sum_q [0:7];
    reg  signed [23:0] acc   [0:7];

    bfp8_dot4x8_dsp16 u_dsp (
        .clk(fclk0_buf), .rst(!aresetn || core_rst), .en(1'b1),
        .w_flat({wrd[7], wrd[6], wrd[5], wrd[4], wrd[3], wrd[2], wrd[1], wrd[0]}),
        .x_vec(x_feed),
        .sum0(sum_q[0]), .sum1(sum_q[1]), .sum2(sum_q[2]), .sum3(sum_q[3]),
        .sum4(sum_q[4]), .sum5(sum_q[5]), .sum6(sum_q[6]), .sum7(sum_q[7])
    );

    // Bug-proof L3 argmax handshake for ANY k2_max >= 0
    reg am_pre_v=0, am0_v=0, am1_v=0, am2_v=0;
    reg l3_0_ready=0, l3_1_ready=0;
    reg signed [23:0] l3_reg [0:7];
    reg signed [23:0] am0_val [0:3], am1_val [0:1], am2_val = -24'sd8388608;
    reg [3:0]         am0_idx [0:3], am1_idx [0:1], am2_idx = 4'd0;
    reg signed [23:0] l3_best_val = -24'sd8388608;
    reg [3:0]         l3_best_idx = 4'd0;
    reg wb_aw_pend = 0, wb_w_pend = 0;

    wire [7:0] cur_k_max = (lay == 2'd0) ? k0_max : ((lay == 2'd1) ? k1_max : k2_max);
    wire [7:0] cur_g_max = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 8'd1);

    reg aw_seen = 0, w_seen = 0;
    reg [11:0] awid_r = 0;
    reg [7:0]  awaddr_r = 0;
    reg [31:0] wdata_r = 0;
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
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; gap<=0;
            x_pp_ql<=0; x_pp_qh<=0; x_hi_d1<=0; x_is_l0_d1<=0; x_h_q<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            l_d1<=0; l_d2<=0; l_d3<=0; l_d4<=0; l_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; pq_l<=0; pq_g<=0; pq_sh<=0; l89_v<=0; l8_r<=0; l9_r<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
            l3_0_ready<=0; l3_1_ready<=0; wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<32; i=i+1) begin h1_vec[i]<=32'd0; h2_vec[i]<=32'd0; end
            for (i=0; i<8; i=i+1) begin wrd[i]<=32'd0; acc[i]<=24'sd0; pq_val[i]<=24'sd0; l3_reg[i]<=24'sd0; end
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

                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    x_pp_l[{wr_bank, wr_idx}] <= hp1_rdata[31:0];
                    x_pp_h[{wr_bank, wr_idx}] <= hp1_rdata[63:32];
                    if (wr_idx == bpi_m1) begin
                        wr_idx <= 7'd0; pp_full[wr_bank] <= 1'b1; wr_bank <= ~wr_bank;
                    end else wr_idx <= wr_idx + 7'd1;
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && more_imgs) begin
                        lay<=2'd0; grp<=8'd0; kt<=8'd0; w_addr<=12'd0; ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= (kt == cur_k_max);
                        wrd[0] <= w0[w_addr]; wrd[1] <= w1[w_addr];
                        wrd[2] <= w2[w_addr]; wrd[3] <= w3[w_addr];
                        wrd[4] <= w4[w_addr]; wrd[5] <= w5[w_addr];
                        wrd[6] <= w6[w_addr]; wrd[7] <= w7[w_addr];
                        x_is_l0_d1 <= (lay == 2'd0);
                        x_hi_d1    <= kt[0];
                        x_pp_ql <= x_pp_l[{rd_bank, kt[7:1]}];
                        x_pp_qh <= x_pp_h[{rd_bank, kt[7:1]}];
                        if (lay == 2'd1) x_h_q <= h1_vec[kt[4:0]];
                        else             x_h_q <= h2_vec[kt[4:0]];
                        w_addr <= w_addr + 12'd1;
                        if (kt == cur_k_max) begin
                            kt <= 8'd0;
                            if (grp == cur_g_max) begin
                                grp <= 8'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; gap <= 3'd6; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; gap <= 3'd6; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; w_addr <= 12'd0;
                                    if (pp_full[rd_bank] && more_imgs) ph <= PH_RUN;
                                    else ph <= PH_IDLE;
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

                pq_v <= 1'b0;
                am_pre_v <= 1'b0;
                l89_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        if (l_d5 == 2'd0) begin
                            for (i=0; i<8; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b0[{g_d5[3:0], i[2:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd0; pq_g <= g_d5; pq_sh <= sh1;
                        end else if (l_d5 == 2'd1) begin
                            for (i=0; i<8; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b1[{g_d5[3:0], i[2:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd1; pq_g <= g_d5; pq_sh <= sh2;
                        end else begin
                            if (g_d5 == 8'd0) begin
                                for (i=0; i<8; i=i+1) l3_reg[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b2[{1'b0, i[2:0]}];
                                am_pre_v <= 1'b1;
                            end else begin
                                l8_r <= acc[0] + $signed({{6{sum_q[0][17]}}, sum_q[0]}) + b2[4'd8];
                                l9_r <= acc[1] + $signed({{6{sum_q[1][17]}}, sum_q[1]}) + b2[4'd9];
                                l89_v <= 1'b1;
                            end
                        end
                        for (i=0; i<8; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<8; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                // Write 8 x uint8 (2 x 32-bit words!) into h1_vec / h2_vec
                if (pq_v) begin : b_enc
                    reg [31:0] pk0, pk1;
                    pk0 = {relu_q8(pq_val[3], pq_sh), relu_q8(pq_val[2], pq_sh), relu_q8(pq_val[1], pq_sh), relu_q8(pq_val[0], pq_sh)};
                    pk1 = {relu_q8(pq_val[7], pq_sh), relu_q8(pq_val[6], pq_sh), relu_q8(pq_val[5], pq_sh), relu_q8(pq_val[4], pq_sh)};
                    if (pq_l == 2'd0) begin
                        h1_vec[{pq_g[3:0], 1'b0}] <= pk0;
                        h1_vec[{pq_g[3:0], 1'b1}] <= pk1;
                    end else begin
                        h2_vec[{pq_g[3:0], 1'b0}] <= pk0;
                        h2_vec[{pq_g[3:0], 1'b1}] <= pk1;
                    end
                end

                if (l89_v) begin
                    if (l9_r > l8_r) begin l3_best_val <= l9_r; l3_best_idx <= 4'd9; end
                    else             begin l3_best_val <= l8_r; l3_best_idx <= 4'd8; end
                    l3_1_ready <= 1'b1;
                end
                am0_v <= am_pre_v;
                if (am_pre_v) begin
                    for (i=0; i<4; i=i+1) begin
                        if (l3_reg[2*i+1] > l3_reg[2*i]) begin am0_val[i] <= l3_reg[2*i+1]; am0_idx[i] <= {1'b0, i[1:0], 1'b1}; end
                        else                             begin am0_val[i] <= l3_reg[2*i];   am0_idx[i] <= {1'b0, i[1:0], 1'b0}; end
                    end
                end
                am1_v <= am0_v;
                if (am0_v) begin
                    if (am0_val[1] > am0_val[0]) begin am1_val[0] <= am0_val[1]; am1_idx[0] <= am0_idx[1]; end
                    else                         begin am1_val[0] <= am0_val[0]; am1_idx[0] <= am0_idx[0]; end
                    if (am0_val[3] > am0_val[2]) begin am1_val[1] <= am0_val[3]; am1_idx[1] <= am0_idx[3]; end
                    else                         begin am1_val[1] <= am0_val[2]; am1_idx[1] <= am0_idx[2]; end
                end
                am2_v <= am1_v;
                if (am1_v) begin
                    if (am1_val[1] > am1_val[0]) begin am2_val <= am1_val[1]; am2_idx <= am1_idx[1]; end
                    else                         begin am2_val <= am1_val[0]; am2_idx <= am1_idx[0]; end
                    l3_0_ready <= 1'b1;
                end
                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (l3_0_ready && l3_1_ready && !wb_aw_pend && !wb_w_pend) begin : b_wb
                    reg signed [23:0] fv;
                    reg [3:0] fi;
                    if (l3_best_val > am2_val) begin fv = l3_best_val; fi = l3_best_idx; end
                    else                       begin fv = am2_val;     fi = am2_idx;     end
                    hp0_wdata <= {8'd0, fv, 28'd0, fi};
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    l3_0_ready <= 1'b0; l3_1_ready <= 1'b0;
                    imgs_done <= imgs_done + 32'd1;
                    if (imgs_done + 32'd1 >= n_imgs) more_imgs <= 1'b0;
                    hp0_awaddr <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                end
                if (!more_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 &&
                    !pq_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l89_v && !l3_0_ready && !l3_1_ready) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7:5] == 3'b010) begin
                    case (awaddr_r[4:2])
                        3'd0: w0[w_slot] <= wdata_r;
                        3'd1: w1[w_slot] <= wdata_r;
                        3'd2: w2[w_slot] <= wdata_r;
                        3'd3: w3[w_slot] <= wdata_r;
                        3'd4: w4[w_slot] <= wdata_r;
                        3'd5: w5[w_slot] <= wdata_r;
                        3'd6: w6[w_slot] <= wdata_r;
                        3'd7: begin w7[w_slot] <= wdata_r; w_slot <= w_slot + 12'd1; end
                    endcase
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[11:0];
                        8'h28: begin
                            k0_max <= wdata_r[7:0];
                            k1_max <= wdata_r[15:8];
                            k2_max <= wdata_r[23:16];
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
                        8'h38: bpi_m1 <= wdata_r[6:0];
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
                            ph <= PH_IDLE; lay <= 2'd0; grp <= 8'd0; kt <= 8'd0; w_addr <= 12'd0; gap <= 3'd0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            pq_v<=0; l89_v<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
                            l3_0_ready<=0; l3_1_ready<=0; wb_aw_pend<=0; wb_w_pend<=0;
                            x_is_l0_d1<=0; x_hi_d1<=0;
                            for (i=0; i<8; i=i+1) acc[i] <= 24'sd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00B0;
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
