`default_nettype none
// Reprogrammable Autonomous 3-Layer MXFP4 MLP Overlay (Design ID: 32'hEBA2_0052)
// Compile ANY new model / weights / layer dims in < 0.05 SECONDS (zero P&R!):
//   - Load weights once via GP0 (0x40..0x7C) into 16x split 32-bit RAMB18E1 (16 KiB!)
//   - Load biases once via GP0 (0x30/0x34) into 3 small on-chip bias arrays
//   - Configure K0/K1/K2 tiles, G0/G1 groups, and sh1/sh2 via 0x28 / 0x2C
//   - Streams ALL images autonomously from HP1 -> L1 -> L2 -> L3 -> argmax -> HP0!
//   - Zero floats, zero ARM work between layers, ZERO DSP48E1!
module ebaz_hp01_mxfp4_mlp_bram (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function [3:0] enc_e2m1_relu;
        input signed [15:0] val;
        input [3:0] shift;
        reg [15:0] a;
        begin
            if (val[15]) enc_e2m1_relu = 4'd0;
            else begin
                a = val[14:0] >> shift;
                if      (a >= 16'd10) enc_e2m1_relu = 4'd7;
                else if (a >= 16'd7)  enc_e2m1_relu = 4'd6;
                else if (a >= 16'd5)  enc_e2m1_relu = 4'd5;
                else if (a >= 16'd4)  enc_e2m1_relu = 4'd4;
                else if (a >= 16'd3)  enc_e2m1_relu = 4'd3;
                else if (a >= 16'd2)  enc_e2m1_relu = 4'd2;
                else if (a >= 16'd1)  enc_e2m1_relu = 4'd1;
                else                  enc_e2m1_relu = 4'd0;
            end
        end
    endfunction

    wire [63:0] gpio_in, gpio_out, gpio_tn;
    wire [3:0]  fclk, fclk_resetn;
    wire        fclk0_buf;
    wire [7:0]  gem_txd;
    wire        mdio_in, mdio_out, mdio_tn;

    // M_AXI_GP0
    wire        gp0_aresetn;
    wire [11:0] gp0_awid, gp0_arid;
    reg  [11:0] gp0_bid = 12'd0, gp0_rid = 12'd0;
    wire [31:0] gp0_awaddr, gp0_araddr, gp0_wdata;
    reg  [31:0] gp0_rdata = 32'd0;
    wire [3:0]  gp0_wstrb;
    wire        gp0_awvalid, gp0_wvalid, gp0_bready, gp0_arvalid, gp0_rready;
    reg         gp0_awready = 1'b1, gp0_wready = 1'b1, gp0_bvalid = 1'b0;
    reg         gp0_arready = 1'b1, gp0_rvalid = 1'b0;

    // S_AXI_HP1 (Read inputs)
    reg  [31:0] hp1_araddr = 32'd0;
    reg  [5:0]  hp1_arid   = 6'd0;
    reg  [3:0]  hp1_arlen  = 4'd15;
    reg         hp1_arvalid = 1'b0;
    wire        hp1_arready;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    wire        hp1_rlast, hp1_rvalid, hp1_rready;

    // S_AXI_HP0 (Write 8 B/img predictions)
    reg  [31:0] hp0_awaddr = 32'd0;
    reg         hp0_awvalid = 1'b0;
    wire        hp0_awready;
    reg  [63:0] hp0_wdata = 64'd0;
    reg         hp0_wvalid = 1'b0;
    wire        hp0_wready;
    wire [1:0]  hp0_bresp;
    wire        hp0_bvalid;
    wire        hp0_bready = 1'b1;

    wire aresetn = gp0_aresetn & fclk_resetn[0];
    assign eth_txd = gem_txd[3:0];
    assign gpio_in[63:2] = 62'd0;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));
    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk), .FCLKRESETN(fclk_resetn),
        .MAXIGP0ACLK(fclk0_buf), .MAXIGP0ARESETN(gp0_aresetn),
        .MAXIGP0AWID(gp0_awid), .MAXIGP0AWADDR(gp0_awaddr),
        .MAXIGP0AWVALID(gp0_awvalid), .MAXIGP0AWREADY(gp0_awready),
        .MAXIGP0WDATA(gp0_wdata), .MAXIGP0WSTRB(gp0_wstrb),
        .MAXIGP0WVALID(gp0_wvalid), .MAXIGP0WREADY(gp0_wready),
        .MAXIGP0BID(gp0_bid), .MAXIGP0BRESP(2'b00),
        .MAXIGP0BVALID(gp0_bvalid), .MAXIGP0BREADY(gp0_bready),
        .MAXIGP0ARID(gp0_arid), .MAXIGP0ARADDR(gp0_araddr),
        .MAXIGP0ARVALID(gp0_arvalid), .MAXIGP0ARREADY(gp0_arready),
        .MAXIGP0RID(gp0_rid), .MAXIGP0RDATA(gp0_rdata),
        .MAXIGP0RRESP(2'b00), .MAXIGP0RLAST(1'b1),
        .MAXIGP0RVALID(gp0_rvalid), .MAXIGP0RREADY(gp0_rready),
        .SAXIHP0ACLK(fclk0_buf),
        .SAXIHP0ARVALID(1'b0), .SAXIHP0RREADY(1'b0),
        .SAXIHP0AWID(6'd0), .SAXIHP0AWADDR(hp0_awaddr),
        .SAXIHP0AWLEN(4'd0), .SAXIHP0AWSIZE(3'b011), .SAXIHP0AWBURST(2'b01),
        .SAXIHP0AWLOCK(2'b00), .SAXIHP0AWCACHE(4'b0011), .SAXIHP0AWPROT(3'b000), .SAXIHP0AWQOS(4'b0000),
        .SAXIHP0AWVALID(hp0_awvalid), .SAXIHP0AWREADY(hp0_awready),
        .SAXIHP0WID(6'd0), .SAXIHP0WDATA(hp0_wdata), .SAXIHP0WSTRB(8'hFF),
        .SAXIHP0WLAST(1'b1), .SAXIHP0WVALID(hp0_wvalid), .SAXIHP0WREADY(hp0_wready),
        .SAXIHP0BRESP(hp0_bresp), .SAXIHP0BVALID(hp0_bvalid), .SAXIHP0BREADY(hp0_bready),
        .SAXIHP0RDISSUECAP1EN(1'b0), .SAXIHP0WRISSUECAP1EN(1'b1),
        .SAXIHP1ACLK(fclk0_buf),
        .SAXIHP1ARID(hp1_arid), .SAXIHP1ARADDR(hp1_araddr),
        .SAXIHP1ARLEN(hp1_arlen), .SAXIHP1ARSIZE(3'b011), .SAXIHP1ARBURST(2'b01),
        .SAXIHP1ARLOCK(2'b00), .SAXIHP1ARCACHE(4'b0011), .SAXIHP1ARPROT(3'b000), .SAXIHP1ARQOS(4'b0000),
        .SAXIHP1ARVALID(hp1_arvalid), .SAXIHP1ARREADY(hp1_arready),
        .SAXIHP1RDATA(hp1_rdata), .SAXIHP1RRESP(hp1_rresp),
        .SAXIHP1RLAST(hp1_rlast), .SAXIHP1RVALID(hp1_rvalid), .SAXIHP1RREADY(hp1_rready),
        .SAXIHP1AWVALID(1'b0), .SAXIHP1WVALID(1'b0), .SAXIHP1BREADY(1'b0),
        .SAXIHP1RDISSUECAP1EN(1'b1), .SAXIHP1WRISSUECAP1EN(1'b0),
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );

    // Explicit 32-bit split BRAM banks: 16 RAMB18E1 = 16 KiB = 256 steps x 8 lanes x 64b!
    reg [31:0] w_l0 [0:255], w_h0 [0:255];
    reg [31:0] w_l1 [0:255], w_h1 [0:255];
    reg [31:0] w_l2 [0:255], w_h2 [0:255];
    reg [31:0] w_l3 [0:255], w_h3 [0:255];
    reg [31:0] w_l4 [0:255], w_h4 [0:255];
    reg [31:0] w_l5 [0:255], w_h5 [0:255];
    reg [31:0] w_l6 [0:255], w_h6 [0:255];
    reg [31:0] w_l7 [0:255], w_h7 [0:255];

    // Writable on-chip bias arrays (up to 64 outputs/layer!)
    reg signed [15:0] b0 [0:63];
    reg signed [15:0] b1 [0:63];
    reg signed [15:0] b2 [0:15];

    reg [31:0] wrd_l [0:7], wrd_h [0:7];
    reg [7:0]  w_slot = 8'd0, bias_idx = 8'd0;

    // Runtime-configurable network shape!
    reg [3:0]  k0_max = 4'd3, k1_max = 4'd1, k2_max = 4'd0; // (k_tiles - 1)
    reg [3:0]  g0_max = 4'd3, g1_max = 4'd1;                 // (n_groups - 1)
    reg [3:0]  sh1 = 4'd4, sh2 = 4'd3;

    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd360, total_beats = 32'd1440;
    reg [31:0] beats_issued = 0, imgs_done = 0, cyc = 0, last_pred = 0;
    reg [3:0]  ar_inf = 0;
    reg [4:0]  b_out  = 0;
    reg        busy = 0, done = 0, err = 0, core_rst = 0;

    // Ping-pong input buffer (2 x 4 x 64b -> supports K0 <= 64)
    reg [63:0] x_pp [0:1][0:3];
    reg [1:0]  pp_full = 2'b00;
    reg        wr_bank = 1'b0, rd_bank = 1'b0;
    reg [1:0]  wr_idx  = 2'd0;

    assign hp1_rready = !busy || !pp_full[wr_bank];
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // Layer-aware pipelined scheduler (1 step/cycle from RAMB18E1!)
    localparam PH_IDLE = 2'd0, PH_RUN = 2'd1, PH_WAIT = 2'd2;
    reg [1:0] ph = PH_IDLE;
    reg [1:0] lay = 2'd0, gap = 2'd0;
    reg [3:0] grp = 4'd0, kt = 4'd0;
    reg [7:0] w_addr = 8'd0;

    reg [63:0] h1_vec [0:3];
    reg [63:0] h2_vec [0:3];
    (* keep = "true" *) reg [63:0] x_cur_r [0:7];

    // 3-cycle pipeline tag tracking (BRAM+x_cur_r -> s1 -> sum_q)
    reg        v_d1=0, v_d2=0, v_d3=0;
    reg [1:0]  l_d1=0, l_d2=0, l_d3=0;
    reg [3:0]  g_d1=0, g_d2=0, g_d3=0;
    reg        e_d1=0, e_d2=0, e_d3=0; // end-of-group (kt == k_max)

    wire signed [15:0] sum_q [0:7];
    wire signed [9:0]  exp_o [0:7];
    reg  signed [15:0] acc   [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_ml
            mxfp4_dot_blk_lut #(.B(16)) u_blk (
                .clk(fclk0_buf), .rst(!aresetn || core_rst), .en(1'b1),
                .exp_a(8'd127), .exp_b(8'd127),
                .a_vec({wrd_h[g], wrd_l[g]}), .b_vec(x_cur_r[g]),
                .sum_q42(sum_q[g]), .exp_out(exp_o[g])
            );
        end
    endgenerate

    // R_ARGMAX_PIPE_ADD: registered L3 sum -> 3-stage binary argmax tree!
    reg am_pre_v=0, am0_v=0, am1_v=0, am2_v=0;
    reg signed [15:0] l3_reg [0:7];
    reg signed [15:0] am0_val [0:3], am1_val [0:1], am2_val = -16'sd32768;
    reg [3:0]         am0_idx [0:3], am1_idx [0:1], am2_idx = 4'd0;
    reg signed [15:0] l3_best_val = -16'sd32768;
    reg [3:0]         l3_best_idx = 4'd0;
    reg wb_aw_pend = 0, wb_w_pend = 0;

    reg aw_seen = 0, w_seen = 0;
    reg [11:0] awid_r = 0;
    reg [7:0]  awaddr_r = 0;
    reg [31:0] wdata_r = 0;
    integer i;

    wire [3:0] cur_k_max = (lay == 2'd0) ? k0_max : ((lay == 2'd1) ? k1_max : k2_max);
    wire [3:0] cur_g_max = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 4'd1);

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; core_rst<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0; last_pred<=0;
            ar_inf<=0; b_out<=0; pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; gap<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; l_d1<=0; l_d2<=0; l_d3<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; e_d1<=0; e_d2<=0; e_d3<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<4; i=i+1) begin h1_vec[i]<=64'd0; h2_vec[i]<=64'd0; end
            for (i=0; i<8; i=i+1) begin
                acc[i]<=16'sd0; wrd_l[i]<=32'd0; wrd_h[i]<=32'd0;
                x_cur_r[i]<=64'd0; l3_reg[i]<=16'sd0;
            end
        end else begin
            core_rst <= 1'b0;
            case ({aw_fire, hp0_bvalid && hp0_bready})
                2'b10: b_out <= b_out + 5'd1;
                2'b01: if (b_out > 5'd0) b_out <= b_out - 5'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bready && hp0_bresp != 2'b00) err <= 1'b1;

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
                    x_pp[wr_bank][wr_idx] <= hp1_rdata;
                    if (wr_idx == k0_max[1:0]) begin
                        wr_idx <= 0; pp_full[wr_bank] <= 1'b1; wr_bank <= ~wr_bank;
                    end else wr_idx <= wr_idx + 2'd1;
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && imgs_done < n_imgs) begin
                        lay<=0; grp<=0; kt<=0; w_addr<=0; ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= (kt == cur_k_max);
                        // Synchronous RAMB18E1 read (all 8 lanes in parallel!)
                        wrd_l[0] <= w_l0[w_addr]; wrd_h[0] <= w_h0[w_addr];
                        wrd_l[1] <= w_l1[w_addr]; wrd_h[1] <= w_h1[w_addr];
                        wrd_l[2] <= w_l2[w_addr]; wrd_h[2] <= w_h2[w_addr];
                        wrd_l[3] <= w_l3[w_addr]; wrd_h[3] <= w_h3[w_addr];
                        wrd_l[4] <= w_l4[w_addr]; wrd_h[4] <= w_h4[w_addr];
                        wrd_l[5] <= w_l5[w_addr]; wrd_h[5] <= w_h5[w_addr];
                        wrd_l[6] <= w_l6[w_addr]; wrd_h[6] <= w_h6[w_addr];
                        wrd_l[7] <= w_l7[w_addr]; wrd_h[7] <= w_h7[w_addr];
                        for (i=0; i<8; i=i+1) begin
                            if (lay == 2'd0)      x_cur_r[i] <= x_pp[rd_bank][kt[1:0]];
                            else if (lay == 2'd1) x_cur_r[i] <= h1_vec[kt[1:0]];
                            else                  x_cur_r[i] <= h2_vec[kt[1:0]];
                        end
                        w_addr <= w_addr + 8'd1;
                        if (kt == cur_k_max) begin
                            kt <= 4'd0;
                            if (grp == cur_g_max) begin
                                grp <= 4'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; gap <= 2'd2; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; gap <= 2'd2; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; w_addr <= 8'd0;
                                    if (pp_full[rd_bank] && imgs_done < n_imgs) ph <= PH_RUN;
                                    else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 4'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_WAIT: if (gap == 2'd0) ph <= PH_RUN; else gap <= gap - 2'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; l_d2 <= l_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; l_d3 <= l_d2; g_d3 <= g_d2; e_d3 <= e_d2;

                am_pre_v <= 1'b0;
                if (v_d3) begin
                    if (e_d3) begin
                        if (l_d3 == 2'd0) begin : b_e1
                            reg [31:0] pk;
                            pk = {
                                enc_e2m1_relu(acc[7] + sum_q[7] + b0[{g_d3[2:0], 3'd7}], sh1),
                                enc_e2m1_relu(acc[6] + sum_q[6] + b0[{g_d3[2:0], 3'd6}], sh1),
                                enc_e2m1_relu(acc[5] + sum_q[5] + b0[{g_d3[2:0], 3'd5}], sh1),
                                enc_e2m1_relu(acc[4] + sum_q[4] + b0[{g_d3[2:0], 3'd4}], sh1),
                                enc_e2m1_relu(acc[3] + sum_q[3] + b0[{g_d3[2:0], 3'd3}], sh1),
                                enc_e2m1_relu(acc[2] + sum_q[2] + b0[{g_d3[2:0], 3'd2}], sh1),
                                enc_e2m1_relu(acc[1] + sum_q[1] + b0[{g_d3[2:0], 3'd1}], sh1),
                                enc_e2m1_relu(acc[0] + sum_q[0] + b0[{g_d3[2:0], 3'd0}], sh1)
                            };
                            if (!g_d3[0]) h1_vec[g_d3[2:1]][31:0]  <= pk;
                            else          h1_vec[g_d3[2:1]][63:32] <= pk;
                        end else if (l_d3 == 2'd1) begin : b_e2
                            reg [31:0] pk;
                            pk = {
                                enc_e2m1_relu(acc[7] + sum_q[7] + b1[{g_d3[2:0], 3'd7}], sh2),
                                enc_e2m1_relu(acc[6] + sum_q[6] + b1[{g_d3[2:0], 3'd6}], sh2),
                                enc_e2m1_relu(acc[5] + sum_q[5] + b1[{g_d3[2:0], 3'd5}], sh2),
                                enc_e2m1_relu(acc[4] + sum_q[4] + b1[{g_d3[2:0], 3'd4}], sh2),
                                enc_e2m1_relu(acc[3] + sum_q[3] + b1[{g_d3[2:0], 3'd3}], sh2),
                                enc_e2m1_relu(acc[2] + sum_q[2] + b1[{g_d3[2:0], 3'd2}], sh2),
                                enc_e2m1_relu(acc[1] + sum_q[1] + b1[{g_d3[2:0], 3'd1}], sh2),
                                enc_e2m1_relu(acc[0] + sum_q[0] + b1[{g_d3[2:0], 3'd0}], sh2)
                            };
                            if (!g_d3[0]) h2_vec[g_d3[2:1]][31:0]  <= pk;
                            else          h2_vec[g_d3[2:1]][63:32] <= pk;
                        end else begin
                            if (g_d3 == 4'd0) begin
                                for (i=0; i<8; i=i+1) l3_reg[i] <= acc[i] + sum_q[i] + b2[{1'b0, i[2:0]}];
                                am_pre_v <= 1'b1;
                            end else begin : b_l3_1
                                reg signed [15:0] l8, l9;
                                l8 = acc[0] + sum_q[0] + b2[4'd8];
                                l9 = acc[1] + sum_q[1] + b2[4'd9];
                                if (l9 > l8) begin l3_best_val <= l9; l3_best_idx <= 4'd9; end
                                else         begin l3_best_val <= l8; l3_best_idx <= 4'd8; end
                            end
                        end
                        for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                    end else begin
                        for (i=0; i<8; i=i+1) acc[i] <= acc[i] + sum_q[i];
                    end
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
                end
                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (am2_v) begin : b_wb
                    reg signed [15:0] fv;
                    reg [3:0] fi;
                    if (l3_best_val > am2_val) begin fv = l3_best_val; fi = l3_best_idx; end
                    else                       begin fv = am2_val;     fi = am2_idx;     end
                    last_pred <= {28'd0, fi};
                    hp0_wdata <= {16'd0, fv, 28'd0, fi};
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    imgs_done <= imgs_done + 32'd1;
                    hp0_awaddr <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                end
                if (imgs_done == n_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 && !am_pre_v && !am0_v && !am1_v && !am2_v) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7:6] == 2'b01) begin
                    case ({awaddr_r[5:3], awaddr_r[2]})
                        4'h0: w_l0[w_slot] <= wdata_r; 4'h1: w_h0[w_slot] <= wdata_r;
                        4'h2: w_l1[w_slot] <= wdata_r; 4'h3: w_h1[w_slot] <= wdata_r;
                        4'h4: w_l2[w_slot] <= wdata_r; 4'h5: w_h2[w_slot] <= wdata_r;
                        4'h6: w_l3[w_slot] <= wdata_r; 4'h7: w_h3[w_slot] <= wdata_r;
                        4'h8: w_l4[w_slot] <= wdata_r; 4'h9: w_h4[w_slot] <= wdata_r;
                        4'hA: w_l5[w_slot] <= wdata_r; 4'hB: w_h5[w_slot] <= wdata_r;
                        4'hC: w_l6[w_slot] <= wdata_r; 4'hD: w_h6[w_slot] <= wdata_r;
                        4'hE: w_l7[w_slot] <= wdata_r; 4'hF: w_h7[w_slot] <= wdata_r;
                    endcase
                end else begin
                    case (awaddr_r[7:2])
                        6'h01: x_base      <= wdata_r;
                        6'h02: y_base      <= wdata_r;
                        6'h07: n_imgs      <= wdata_r;
                        6'h08: total_beats <= wdata_r;
                        6'h09: w_slot      <= wdata_r[7:0];
                        6'h0A: begin k0_max <= wdata_r[3:0]; k1_max <= wdata_r[11:8]; k2_max <= wdata_r[19:16]; end
                        6'h0B: begin g0_max <= wdata_r[3:0]; g1_max <= wdata_r[11:8]; sh1 <= wdata_r[19:16]; sh2 <= wdata_r[23:20]; end
                        6'h0C: bias_idx    <= wdata_r[7:0];
                        6'h0D: begin
                            if (bias_idx[7:6] == 2'd0)      b0[bias_idx[5:0]] <= wdata_r[15:0];
                            else if (bias_idx[7:6] == 2'd1) b1[bias_idx[5:0]] <= wdata_r[15:0];
                            else                            b2[bias_idx[3:0]] <= wdata_r[15:0];
                        end
                        6'h03: begin
                            if (wdata_r[1]) begin
                                busy<=0; done<=0; err<=0; core_rst<=1; ph<=PH_IDLE;
                                hp1_arvalid<=0; hp0_awvalid<=0; hp0_wvalid<=0;
                                ar_inf<=0; b_out<=0; imgs_done<=0; cyc<=0;
                                pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
                                v_d1<=0; v_d2<=0; v_d3<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
                                wb_aw_pend<=0; wb_w_pend<=0;
                                for (i=0; i<8; i=i+1) acc[i]<=16'sd0;
                            end else if (wdata_r[0] && !busy) begin
                                busy<=1; done<=0; err<=0; core_rst<=1; ph<=PH_IDLE;
                                hp1_araddr<=x_base; hp1_arid<=0; hp0_awaddr<=y_base;
                                beats_issued<=total_beats;
                                hp1_arlen<=(total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                                hp1_arvalid<=1'b1;
                                ar_inf<=0; b_out<=0; imgs_done<=0; cyc<=0;
                                pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
                                v_d1<=0; v_d2<=0; v_d3<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0;
                                wb_aw_pend<=0; wb_w_pend<=0;
                                for (i=0; i<8; i=i+1) acc[i]<=16'sd0;
                            end
                        end
                        default: ;
                    endcase
                end
                gp0_bid<=awid_r; gp0_bvalid<=1; aw_seen<=0; w_seen<=0;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end
            if (gp0_arvalid && gp0_arready) begin
                gp0_arready<=0; gp0_rid<=gp0_arid; gp0_rvalid<=1;
                case (gp0_araddr[7:2])
                    6'h00: gp0_rdata <= 32'hEBA2_0052;
                    6'h01: gp0_rdata <= x_base; 6'h02: gp0_rdata <= y_base;
                    6'h04: gp0_rdata <= {29'd0, err, done, busy};
                    6'h05: gp0_rdata <= cyc; 6'h06: gp0_rdata <= imgs_done;
                    6'h07: gp0_rdata <= n_imgs; 6'h08: gp0_rdata <= total_beats;
                    6'h09: gp0_rdata <= last_pred;
                    default: gp0_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
