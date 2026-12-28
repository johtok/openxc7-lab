`default_nettype none
// Native 4-Gate Streaming LSTM + FC BFP8 Overlay (T=28, F=28, H=32, C=10)
// Design ID: 32'hEBA2_00C3
//   - Reuses bfp8_dot4x16_sm_dsp32 (16 lanes x 4 k = 64 MAC/cyc, 32 DSP48E1!)
//   - 16 x (128 x 32b) weight BRAMs: slots 0..119 = LSTM gates (i,f,g,o), 120..127 = FC(32->10)
//   - 256-entry hardware sigmoid/tanh/tanh(c) LUTs + exact Q7 cell/hidden state update!
//   - Note: LSTM hidden state h_t is SIGNED [-127, 127] -> passes sign bits x_sgn to dot4x16!
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C3
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * 98)
//   0x24 (W): w_slot (0..127)
//   0x2C (W): {28'd0, sh_g[3:0]}
//   0x30 (W): bias_idx (0..137)   0x34 (W): bias_data (24b signed, auto-inc)
//   0x38 (W): lut_idx (0..255)    0x3C (W): {8'd0, tanhc[7:0], tanh[7:0], sig[7:0]} (auto-inc)
//   0x80..0xBC (W): 16 x 32b weight words (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bfp8_lstm_dsp32 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function [7:0] clip_q4_4;
        input signed [23:0] val;
        input [3:0] shift;
        reg signed [23:0] s;
        begin
            s = val >>> shift;
            if (s > 24'sd127)       clip_q4_4 = 8'd127;
            else if (s < -24'sd128) clip_q4_4 = 8'h80;
            else                    clip_q4_4 = s[7:0];
        end
    endfunction

    function [7:0] tc_to_sm8;
        input signed [7:0] v;
        reg [7:0] mag;
        begin
            if (v[7]) begin
                mag = (~v) + 8'd1;
                tc_to_sm8 = {1'b1, mag[6:0]};
            end else begin
                tc_to_sm8 = {1'b0, v[6:0]};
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

    // Weight BRAMs: 16 x (128 x 32b) -> slots 0..119 = LSTM gates, 120..127 = FC(32->10)
    reg  [31:0] wrd [0:15];
    reg  [6:0]  w_slot = 7'd0;
    wire [6:0]  eff_w_addr;
    wire        gp0_w_fire;
    wire [3:0]  gp0_w_lane;
    wire [31:0] gp0_w_val;

    genvar gl;
    generate
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_wbram
            (* ram_style = "block" *) reg [31:0] mem [0:127];
            always @(posedge fclk0_buf) begin
                if (gp0_w_fire && gp0_w_lane == gl[3:0]) mem[w_slot] <= gp0_w_val;
                wrd[gl] <= mem[eff_w_addr];
            end
        end
    endgenerate

    // Sequence input buffer: 28x28 bytes = 196 x 32b words (1 RAMB18E1!)
    // DMA packs 64b -> write lo32/hi32 over 2 cycles (196 cyc << 4,600 compute cyc!)
    (* ram_style = "block" *) reg [31:0] x_seq [0:255];

    // Biases: b_g[0..127] (gates i,f,g,o), b_c[0..9] (FC)
    (* ram_style = "distributed" *) reg signed [23:0] b_g [0:127];
    (* ram_style = "distributed" *) reg signed [23:0] b_c [0:9];

    // Activation LUTs (256 entries each, tiny distributed RAM)
    (* ram_style = "distributed" *) reg [7:0] sig_lut   [0:255];
    (* ram_style = "distributed" *) reg signed [7:0] tanh_lut  [0:255];
    (* ram_style = "distributed" *) reg signed [7:0] tanhc_lut [0:255];

    // LSTM state (H=32) & gate pre-activations (Q4.4 bytes)
    reg signed [11:0] c_st [0:31];
    reg        [31:0] h_sm [0:7];   // 8 x 32b words = 32 x 8-bit sign-magnitude!
    reg        [7:0]  zi [0:31], zf [0:31], zg [0:31], zo [0:31];

    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [3:0]  sh_g=4'd10;
    reg [7:0]  bias_idx=0, lut_idx=0;

    reg        busy=0, done=0, err=0, core_rst=0, more_imgs=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // DMA 64b -> 2x32b unpack
    reg [31:0] dm_hi=0;
    reg        dm_pend=0;
    reg [6:0]  dm_beat_cnt=0;
    reg [7:0]  x_wr_w=0;
    reg        img_ready=0;

    // FSM
    localparam PH_IDLE=3'd0, PH_MAT=3'd1, PH_WAIT=3'd2, PH_UPD=3'd3, PH_FC=3'd4;
    reg [2:0]  ph=PH_IDLE, next_ph=PH_IDLE;
    reg [4:0]  t_step=0;   // 0..27
    reg [2:0]  grp=0;      // 0..7 (LSTM 4*32 = 8x16)
    reg [3:0]  kt=0;       // 0..14 (LSTM u=60 = 15x4), 0..7 (FC h=32 = 8x4)
    reg [3:0]  gap=0;
    reg [5:0]  upd_i=0;    // 0..31 (plus pipeline drain)

    wire [7:0] x_raddr = (t_step * 8'd7) + {4'd0, kt};
    assign eff_w_addr = (ph == PH_FC) ? (7'd120 + {3'd0, kt}) : (({4'd0, grp} * 7'd15) + {3'd0, kt});
    wire is_last_kt = (ph == PH_FC) ? (kt == 4'd7) : (kt == 4'd14);

    // 5-cycle datapath alignment
    reg [31:0] x_q=0, h_q=0;
    reg        is_h_d1=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg        fc_d1=0, fc_d2=0, fc_d3=0, fc_d4=0, fc_d5=0;
    reg [2:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [511:0] w_sm = {
        wrd[15], wrd[14], wrd[13], wrd[12], wrd[11], wrd[10], wrd[9],  wrd[8],
        wrd[7],  wrd[6],  wrd[5],  wrd[4],  wrd[3],  wrd[2],  wrd[1],  wrd[0]
    };
    wire [31:0] x_vec = is_h_d1 ? h_q : x_q;
    wire [27:0] x_mag = {x_vec[30:24], x_vec[22:16], x_vec[14:8], x_vec[6:0]};
    wire [3:0]  x_sgn = is_h_d1 ? {x_vec[31], x_vec[23], x_vec[15], x_vec[7]} : 4'd0;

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
    reg [2:0]         pq_g=0;
    reg signed [23:0] pq_val [0:15];

    // 3-stage pipelined cell/hidden update (idx = 0..31)
    reg               u1_v=0, u2_v=0, u3_v=0;
    reg [4:0]         u1_i=0, u2_i=0, u3_i=0;
    reg signed [11:0] u1_c=0;
    reg signed [7:0]  u1_it=0, u1_ft=0, u1_gt=0, u1_ot=0;
    reg signed [7:0]  u2_ot=0;
    reg signed [11:0] u2_cn=0;
    reg signed [7:0]  u3_thc=0, u3_ot=0;

    // FC argmax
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

    assign hp1_rready = !dm_pend && !img_ready && busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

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
            ar_inf<=0; b_out<=0;
            dm_hi<=0; dm_pend<=0; dm_beat_cnt<=0; x_wr_w<=0; img_ready<=0;
            ph<=PH_IDLE; next_ph<=PH_IDLE; t_step<=0; grp<=0; kt<=0; gap<=0; upd_i<=0;
            is_h_d1<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            fc_d1<=0; fc_d2<=0; fc_d3<=0; fc_d4<=0; fc_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; u1_v<=0; u2_v<=0; u3_v<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
            wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
            for (i=0; i<32; i=i+1) c_st[i] <= 12'sd0;
            for (i=0; i<8; i=i+1)  h_sm[i] <= 32'd0;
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

                // DMA 64b -> 2 x 32b into x_seq (196 cyc/seq)
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    x_seq[x_wr_w] <= hp1_rdata[31:0];
                    x_wr_w  <= x_wr_w + 8'd1;
                    dm_hi   <= hp1_rdata[63:32];
                    dm_pend <= 1'b1;
                end else if (dm_pend) begin
                    x_seq[x_wr_w] <= dm_hi;
                    dm_pend <= 1'b0;
                    if (dm_beat_cnt == 7'd97) begin
                        dm_beat_cnt <= 7'd0;
                        x_wr_w      <= 8'd0;
                        img_ready   <= 1'b1;
                    end else begin
                        dm_beat_cnt <= dm_beat_cnt + 7'd1;
                        x_wr_w      <= x_wr_w + 8'd1;
                    end
                end

                // Synchronous reads aligned to d1
                x_q <= x_seq[x_raddr];
                h_q <= (ph == PH_FC) ? h_sm[kt[2:0]] : h_sm[kt - 4'd7];

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (img_ready && more_imgs) begin
                        t_step<=0; grp<=0; kt<=0; upd_i<=0;
                        for (i=0; i<32; i=i+1) c_st[i] <= 12'sd0;
                        for (i=0; i<8; i=i+1)  h_sm[i] <= 32'd0;
                        ph <= PH_MAT;
                    end
                    PH_MAT: begin
                        v_d1 <= 1'b1; fc_d1 <= 1'b0; g_d1 <= grp; e_d1 <= is_last_kt;
                        is_h_d1 <= (kt >= 4'd7);
                        if (kt == 4'd14) begin
                            kt <= 4'd0;
                            if (grp == 3'd7) begin
                                grp <= 3'd0;
                                gap <= 4'd7; next_ph <= PH_UPD; ph <= PH_WAIT;
                            end else grp <= grp + 3'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_WAIT: if (gap == 4'd0) ph <= next_ph; else gap <= gap - 4'd1;
                    PH_UPD: begin
                        if (upd_i == 6'd31) begin
                            upd_i <= 6'd0;
                            if (t_step == 5'd27) begin
                                t_step <= 5'd0;
                                img_ready <= 1'b0;
                                gap <= 4'd4; next_ph <= PH_FC; ph <= PH_WAIT;
                            end else begin
                                t_step <= t_step + 5'd1;
                                gap <= 4'd4; next_ph <= PH_MAT; ph <= PH_WAIT;
                            end
                        end else upd_i <= upd_i + 6'd1;
                    end
                    PH_FC: begin
                        v_d1 <= 1'b1; fc_d1 <= 1'b1; g_d1 <= 3'd0; e_d1 <= is_last_kt;
                        is_h_d1 <= 1'b1;
                        if (kt == 4'd7) begin
                            kt <= 4'd0;
                            ph <= PH_IDLE;
                        end else kt <= kt + 4'd1;
                    end
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; fc_d2 <= fc_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; fc_d3 <= fc_d2; g_d3 <= g_d2; e_d3 <= e_d2;
                v_d4 <= v_d3; fc_d4 <= fc_d3; g_d4 <= g_d3; e_d4 <= e_d3;
                v_d5 <= v_d4; fc_d5 <= fc_d4; g_d5 <= g_d4; e_d5 <= e_d4;

                pq_v <= 1'b0; am_pre_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        if (fc_d5) begin
                            for (i=0; i<10; i=i+1) l3_reg[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b_c[i[3:0]];
                            am_pre_v <= 1'b1;
                        end else begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b_g[{g_d5, i[3:0]}];
                            pq_v <= 1'b1; pq_g <= g_d5;
                        end
                        for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                // Capture quantized Q4.4 gate pre-activations
                if (pq_v) begin
                    case (pq_g)
                        3'd0: for (i=0; i<16; i=i+1) zi[i]    <= clip_q4_4(pq_val[i], sh_g);
                        3'd1: for (i=0; i<16; i=i+1) zi[i+16] <= clip_q4_4(pq_val[i], sh_g);
                        3'd2: for (i=0; i<16; i=i+1) zf[i]    <= clip_q4_4(pq_val[i], sh_g);
                        3'd3: for (i=0; i<16; i=i+1) zf[i+16] <= clip_q4_4(pq_val[i], sh_g);
                        3'd4: for (i=0; i<16; i=i+1) zg[i]    <= clip_q4_4(pq_val[i], sh_g);
                        3'd5: for (i=0; i<16; i=i+1) zg[i+16] <= clip_q4_4(pq_val[i], sh_g);
                        3'd6: for (i=0; i<16; i=i+1) zo[i]    <= clip_q4_4(pq_val[i], sh_g);
                        3'd7: for (i=0; i<16; i=i+1) zo[i+16] <= clip_q4_4(pq_val[i], sh_g);
                    endcase
                end

                // 3-stage cell & hidden state update pipeline (1 element/cycle)
                u1_v <= (ph == PH_UPD);
                if (ph == PH_UPD) begin
                    u1_i  <= upd_i[4:0];
                    u1_c  <= c_st[upd_i[4:0]];
                    u1_it <= $signed({1'b0, sig_lut[zi[upd_i[4:0]]][6:0]});
                    u1_ft <= $signed({1'b0, sig_lut[zf[upd_i[4:0]]][6:0]});
                    u1_gt <= tanh_lut[zg[upd_i[4:0]]];
                    u1_ot <= $signed({1'b0, sig_lut[zo[upd_i[4:0]]][6:0]});
                end
                u2_v <= u1_v;
                if (u1_v) begin : b_u2
                    reg signed [21:0] cs;
                    reg signed [14:0] css;
                    cs  = (u1_ft * u1_c + u1_it * u1_gt) >>> 7;
                    if (cs > 22'sd511)       u2_cn <= 12'sd511;
                    else if (cs < -22'sd512) u2_cn <= -12'sd512;
                    else                     u2_cn <= cs[11:0];
                    u2_i  <= u1_i;
                    u2_ot <= u1_ot;
                end
                u3_v <= u2_v;
                if (u2_v) begin : b_u3
                    reg signed [11:0] cq;
                    reg [7:0]         cqb;
                    c_st[u2_i] <= u2_cn;
                    cq = u2_cn >>> 2;
                    if (cq > 12'sd127)       cqb = 8'd127;
                    else if (cq < -12'sd128) cqb = 8'h80;
                    else                     cqb = cq[7:0];
                    u3_thc <= tanhc_lut[cqb];
                    u3_ot  <= u2_ot;
                    u3_i   <= u2_i;
                end
                if (u3_v) begin : b_u4
                    reg signed [15:0] hp;
                    reg signed [7:0]  hc;
                    reg [7:0]         hsm;
                    hp = (u3_ot * u3_thc) >>> 7;
                    if (hp > 16'sd127)       hc = 8'sd127;
                    else if (hp < -16'sd127) hc = -8'sd127;
                    else                     hc = hp[7:0];
                    hsm = tc_to_sm8(hc);
                    case (u3_i[1:0])
                        2'd0: h_sm[u3_i[4:2]][7:0]   <= hsm;
                        2'd1: h_sm[u3_i[4:2]][15:8]  <= hsm;
                        2'd2: h_sm[u3_i[4:2]][23:16] <= hsm;
                        2'd3: h_sm[u3_i[4:2]][31:24] <= hsm;
                    endcase
                end

                // 3-stage argmax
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
                    !pq_v && !u1_v && !u2_v && !u3_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l3_ready) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7]) begin
                    if (awaddr_r[5:2] == 4'd15) w_slot <= w_slot + 7'd1;
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[6:0];
                        8'h2C: sh_g        <= wdata_r[3:0];
                        8'h30: bias_idx    <= wdata_r[7:0];
                        8'h34: begin
                            if (bias_idx < 8'd128) b_g[bias_idx[6:0]] <= wdata_r[23:0];
                            else                   b_c[bias_idx[3:0]] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 8'd1;
                        end
                        8'h38: lut_idx <= wdata_r[7:0];
                        8'h3C: begin
                            sig_lut[lut_idx]   <= wdata_r[7:0];
                            tanh_lut[lut_idx]  <= wdata_r[15:8];
                            tanhc_lut[lut_idx] <= wdata_r[23:16];
                            lut_idx <= lut_idx + 8'd1;
                        end
                        8'h0C: if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0; core_rst <= 1'b1;
                            more_imgs <= (n_imgs != 32'd0);
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr <= y_base; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            imgs_done <= 32'd0; cyc <= 32'd0; ar_inf <= 4'd0; b_out <= 5'd0;
                            dm_pend <= 1'b0; dm_beat_cnt <= 7'd0; x_wr_w <= 8'd0; img_ready <= 1'b0;
                            ph <= PH_IDLE; next_ph <= PH_IDLE; t_step<=0; grp<=0; kt<=0; gap<=0; upd_i<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            fc_d1<=0; fc_d2<=0; fc_d3<=0; fc_d4<=0; fc_d5<=0;
                            pq_v<=0; u1_v<=0; u2_v<=0; u3_v<=0;
                            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                            for (i=0; i<32; i=i+1) c_st[i] <= 12'sd0;
                            for (i=0; i<8; i=i+1)  h_sm[i] <= 32'd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00C3;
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
