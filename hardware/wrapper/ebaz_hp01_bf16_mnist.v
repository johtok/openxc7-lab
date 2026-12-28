`default_nettype none
// Native BF16 (E8M7) HP0/HP1 DMA MLP Accelerator (64->32->16->10 & programmable)
// Design ID: 32'hEBA2_00C9 (Full MNIST 784->64->32->10 Native BF16, 32+1 RAMB36E1)
//   - Uses 8x bf16_mul_2lane_dsp (16 lanes/cyc, 16-bit true BF16 weights & inputs!)
//   - Full 8-bit exponent tracking + dynamic alignment into 32-bit signed accumulator
//   - Output ReLU + shift -> exact BF16 hidden activations (zero external conversion!)
//   - Fits 64->32->16->10 (digits_mlp), 128->64->32->10 (mnist_k128_s), etc.
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C6
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * K0/4)
//   0x24 (W): w_slot (0..511)
//   0x28 (W): {8'd0, k2_max[7:0], k1_max[7:0], k0_max[7:0]}
//   0x2C (W): {8'd0, l2_base[9:0] -> see 0x3C; g1_max[7:0], g0_max[7:0]}
//   0x30 (W): bias_idx   0x34 (W): bias_data (32-bit signed anchored, auto-inc)
//   0x38 (W): bpi_m1 (K0/4 - 1)   0x3C (W): l2_base (9-bit)
//   0x40 (W): l3_base (9-bit)     0x44 (W): {8'd0, e_anc2[7:0], e_anc1[7:0], e_anc0[7:0]}
//   0x80..0xBC (W): 16 x 16b BF16 weight words (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bf16_mnist (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    // Align BF16 product (sgn, exp_p = ea + eb - 127, p = ma * mb [16b]) to signed 32b at anchor e_anc
    // Value represented: (+/- p) * 2^(exp_p - e_anc + 6)
    function signed [31:0] bf16_prod_align;
        input        sgn;
        input [7:0]  ea, eb;
        input [15:0] p;
        input [7:0]  e_anc;
        reg signed [10:0] sh;
        reg [31:0] mag;
        begin
            if (ea == 8'd0 || eb == 8'd0 || p == 16'd0) begin
                bf16_prod_align = 32'sd0;
            end else begin
                sh = $signed({3'd0, ea}) + $signed({3'd0, eb}) - 11'sd127 - $signed({3'd0, e_anc}) + 11'sd6;
                if (sh >= 11'sd0) begin
                    if (sh > 11'sd15) mag = 32'h7FFF_FFFF;
                    else              mag = {16'd0, p} << sh[4:0];
                end else begin
                    if (sh < -11'sd16) mag = 32'd0;
                    else               mag = {16'd0, p} >> (-sh[4:0]);
                end
                bf16_prod_align = sgn ? -$signed(mag) : $signed(mag);
            end
        end
    endfunction

    // Convert non-negative 32-bit anchored ReLU accumulator back to BF16 (16-bit)
    function [15:0] acc_to_bf16_relu;
        input signed [31:0] val;
        input [7:0] e_anc;
        reg [31:0] mag;
        reg [4:0]  msb;
        reg [7:0]  exp_out;
        reg [6:0]  mant;
        integer k;
        begin
            if (val <= 32'sd0) begin
                acc_to_bf16_relu = 16'd0;
            end else begin
                mag = val[31:0];
                msb = 5'd0;
                for (k = 0; k < 31; k = k + 1)
                    if (mag[k]) msb = k[4:0];
                // Value = mag * 2^(e_anc - 20)
                exp_out = e_anc + {3'd0, msb} - 8'd20;
                if (msb >= 5'd7) mant = (mag >> (msb - 5'd7)) & 7'h7F;
                else             mant = (mag << (5'd7 - msb)) & 7'h7F;
                acc_to_bf16_relu = {1'b0, exp_out, mant};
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

    // Weight BRAM: 16 x (4096 x 16b) true BF16 weights -> 32 RAMB36E1 (64 RAMB18E1)!
    reg [15:0] wrd [0:15];
    reg [11:0] w_slot = 12'd0;
    wire [11:0] eff_w_addr;
    wire       gp0_w_fire;
    wire [3:0] gp0_w_lane;
    wire [15:0] gp0_w_val;

    genvar gl;
    generate
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_wbram
            (* ram_style = "block" *) reg [15:0] mem [0:4095];
            always @(posedge fclk0_buf) begin
                if (gp0_w_fire && gp0_w_lane == gl[3:0]) mem[w_slot] <= gp0_w_val;
                wrd[gl] <= mem[eff_w_addr];
            end
        end
    endgenerate

    // Ping-pong BF16 input buffer (up to 1024 x 16b per image -> 1 RAMB36E1!)
    reg        wr_bank=0, rd_bank=0;
    reg [9:0]  kt=0;
    (* ram_style = "block" *) reg [15:0] x_pp [0:2047];
    reg [15:0] x_pp_rd = 16'd0;
    reg [15:0] x_pp_wd = 16'd0;
    reg        x_pp_we = 1'b0;
    reg [10:0] x_pp_wa = 11'd0;
    always @(posedge fclk0_buf) begin
        if (x_pp_we) x_pp[x_pp_wa] <= x_pp_wd;
        x_pp_rd <= x_pp[{rd_bank, kt}];
    end
    (* ram_style = "distributed" *) reg [15:0] h1_vec [0:63];
    (* ram_style = "distributed" *) reg [15:0] h2_vec [0:31];

    // Anchored 32-bit signed biases: 64 (L1) + 32 (L2) + 16 (L3)
    (* ram_style = "distributed" *) reg signed [31:0] b0 [0:63];
    (* ram_style = "distributed" *) reg signed [31:0] b1 [0:31];
    (* ram_style = "distributed" *) reg signed [31:0] b2 [0:15];

    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [9:0]  k0_max=10'd783, k1_max=10'd63, k2_max=10'd31;
    reg [7:0]  g0_max=8'd3, g1_max=8'd1;
    reg [7:0]  e_anc0=8'd127, e_anc1=8'd127, e_anc2=8'd127;
    reg [6:0]  bias_idx=0;
    reg [7:0]  bpi_m1=8'd195;
    reg [11:0] l2_base=12'd3136, l3_base=12'd3264;

    reg        busy=0, done=0, err=0, core_rst=0, more_imgs=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // DMA 64b beat -> 4 x BF16 unpack (4 cycles/beat)
    reg [63:0] dm_word=0;
    reg [1:0]  dm_sub=0;
    reg        dm_pend=0;
    reg [7:0]  dm_beat=0;
    reg [9:0]  x_wr_idx=0;
    reg [1:0]  pp_full=0;

    localparam PH_IDLE=2'd0, PH_RUN=2'd1, PH_WAIT=2'd2;
    reg [1:0] ph=PH_IDLE, lay=0;
    reg [7:0] grp=0;
    reg [11:0] w_addr=0;
    reg [4:0] gap=0;

    assign eff_w_addr = w_addr;
    wire is_last_kt = (kt == ((lay == 2'd0) ? k0_max : ((lay == 2'd1) ? k1_max : k2_max)));
    wire [7:0] cur_g_max = (lay == 2'd0) ? g0_max : ((lay == 2'd1) ? g1_max : 8'd0);

    // 5-cycle pipeline: 1 (BRAM rd) + 3 (bf16_mul_2lane_dsp) + 1 (bf16_prod_align reg!)
    reg [15:0] x_q=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [1:0]  l_d1=0, l_d2=0, l_d3=0, l_d4=0, l_d5=0;
    reg [7:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;
    reg [15:0] x_s_d2=0, x_s_d3=0, x_s_d4=0;
    reg [7:0]  xe_d2=0, xe_d3=0, xe_d4=0;
    reg        xs_d2=0, xs_d3=0, xs_d4=0;
    reg [7:0]  we_d2 [0:15], we_d3 [0:15], we_d4 [0:15];
    reg        ws_d2 [0:15], ws_d3 [0:15], ws_d4 [0:15];
    reg signed [31:0] pa_d5 [0:15];

    wire [15:0] x_eff = (l_d1 == 2'd0) ? x_pp_rd : x_q;
    wire [7:0] xm = (x_eff[14:7] == 8'd0) ? 8'd0 : {1'b1, x_eff[6:0]};
    wire [15:0] prod_q [0:15];
    genvar gp;
    generate
        for (gp = 0; gp < 8; gp = gp + 1) begin : g_bf16
            wire [7:0] m0 = (wrd[gp*2][14:7]   == 8'd0) ? 8'd0 : {1'b1, wrd[gp*2][6:0]};
            wire [7:0] m1 = (wrd[gp*2+1][14:7] == 8'd0) ? 8'd0 : {1'b1, wrd[gp*2+1][6:0]};
            bf16_mul_2lane_dsp u_mul (
                .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
                .a0_m(m0), .a1_m(m1), .b_m(xm),
                .p0(prod_q[gp*2]), .p1(prod_q[gp*2+1])
            );
        end
    endgenerate

    reg signed [31:0] acc [0:15];
    reg               pq_v=0;
    reg [1:0]         pq_l=0;
    reg [7:0]         pq_g=0;
    // Shared single-lane ReLU->BF16 converter state (replaces 16x giant priority encoders!)
    reg               enc_v=0;
    reg [1:0]         enc_l=0;
    reg [7:0]         enc_g=0;
    reg [3:0]         enc_i=0;
    reg signed [31:0] pq_val [0:15];

    reg signed [31:0] l3_reg [0:9];
    reg               am_pre_v=0, am0_v=0, am1_v=0, am2_v=0;
    reg signed [31:0] am0_val [0:4], am1_val [0:2], am2_val=0;
    reg [3:0]         am0_idx [0:4], am1_idx [0:2], am2_idx=0;
    reg               l3_ready=0;
    reg               wb_aw_pend=0, wb_w_pend=0;

    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    assign gp0_w_fire = aw_seen && w_seen && !gp0_bvalid && awaddr_r[7];
    assign gp0_w_lane = awaddr_r[5:2];
    assign gp0_w_val  = wdata_r[15:0];

    assign hp1_rready = !pp_full[wr_bank] && !dm_pend && busy;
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
            beats_issued<=0; imgs_done<=0; cyc<=0; ar_inf<=0; b_out<=0;
            dm_word<=0; dm_sub<=0; dm_pend<=0; dm_beat<=0; x_wr_idx<=0;
            pp_full<=0; wr_bank<=0; rd_bank<=0;
            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; gap<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            pq_v<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
            wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<16; i=i+1) acc[i] <= 32'sd0;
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

                // DMA 64b -> 4 x BF16 unpack
                x_pp_we <= 1'b0;
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    dm_word <= hp1_rdata; dm_sub <= 2'd0; dm_pend <= 1'b1;
                end else if (dm_pend) begin
                    x_pp_we <= 1'b1; x_pp_wa <= {wr_bank, x_wr_idx}; x_pp_wd <= dm_word[15:0];
                    dm_word <= {16'd0, dm_word[63:16]};
                    if (dm_sub == 2'd3) begin
                        dm_pend <= 1'b0;
                        if (dm_beat == bpi_m1) begin
                            dm_beat <= 8'd0; x_wr_idx <= 10'd0;
                            pp_full[wr_bank] <= 1'b1; wr_bank <= ~wr_bank;
                        end else begin
                            dm_beat <= dm_beat + 8'd1; x_wr_idx <= x_wr_idx + 10'd1;
                        end
                    end else begin
                        dm_sub <= dm_sub + 2'd1; x_wr_idx <= x_wr_idx + 10'd1;
                    end
                end

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (pp_full[rd_bank] && more_imgs) begin
                        lay<=2'd0; grp<=8'd0; kt<=10'd0; w_addr<=12'd0; ph<=PH_RUN;
                    end
                    PH_RUN: begin
                        v_d1 <= 1'b1; l_d1 <= lay; g_d1 <= grp; e_d1 <= is_last_kt;
                        if (lay == 2'd0)      x_q <= x_pp_rd;
                        else if (lay == 2'd1) x_q <= h1_vec[kt[5:0]];
                        else                  x_q <= h2_vec[kt[4:0]];
                        w_addr <= w_addr + 12'd1;
                        if (is_last_kt) begin
                            kt <= 10'd0;
                            if (grp == cur_g_max) begin
                                grp <= 8'd0;
                                if (lay == 2'd0) begin
                                    pp_full[rd_bank] <= 1'b0; rd_bank <= ~rd_bank;
                                    lay <= 2'd1; w_addr <= l2_base; gap <= 5'd23; ph <= PH_WAIT;
                                end else if (lay == 2'd1) begin
                                    lay <= 2'd2; w_addr <= l3_base; gap <= 5'd23; ph <= PH_WAIT;
                                end else begin
                                    lay <= 2'd0; w_addr <= 12'd0;
                                    if (pp_full[rd_bank] && more_imgs) ph <= PH_RUN;
                                    else ph <= PH_IDLE;
                                end
                            end else grp <= grp + 8'd1;
                        end else kt <= kt + 10'd1;
                    end
                    PH_WAIT: if (gap == 5'd0) ph <= PH_RUN; else gap <= gap - 5'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; l_d2 <= l_d1; g_d2 <= g_d1; e_d2 <= e_d1;
                v_d3 <= v_d2; l_d3 <= l_d2; g_d3 <= g_d2; e_d3 <= e_d2;
                v_d4 <= v_d3; l_d4 <= l_d3; g_d4 <= g_d3; e_d4 <= e_d3;

                xs_d2 <= x_eff[15]; xe_d2 <= x_eff[14:7];
                xs_d3 <= xs_d2;   xe_d3 <= xe_d2;
                xs_d4 <= xs_d3;   xe_d4 <= xe_d3;
                for (i=0; i<16; i=i+1) begin
                    ws_d2[i] <= wrd[i][15]; we_d2[i] <= wrd[i][14:7];
                    ws_d3[i] <= ws_d2[i];   we_d3[i] <= we_d2[i];
                    ws_d4[i] <= ws_d3[i];   we_d4[i] <= we_d3[i];
                end

                v_d5 <= v_d4; l_d5 <= l_d4; g_d5 <= g_d4; e_d5 <= e_d4;
                if (v_d4) begin : b_align
                    reg [7:0] anc;
                    anc = (l_d4 == 2'd0) ? e_anc0 : ((l_d4 == 2'd1) ? e_anc1 : e_anc2);
                    for (i=0; i<16; i=i+1)
                        pa_d5[i] <= bf16_prod_align(xs_d4^ws_d4[i], xe_d4, we_d4[i], prod_q[i], anc);
                end

                pq_v <= 1'b0; am_pre_v <= 1'b0;
                if (v_d5) begin : b_acc
                    if (e_d5) begin
                        if (l_d5 == 2'd0) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + pa_d5[i] + b0[{g_d5[1:0], i[3:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd0; pq_g <= g_d5;
                        end else if (l_d5 == 2'd1) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + pa_d5[i] + b1[{g_d5[0], i[3:0]}];
                            pq_v <= 1'b1; pq_l <= 2'd1; pq_g <= g_d5;
                        end else begin
                            for (i=0; i<10; i=i+1) l3_reg[i] <= acc[i] + pa_d5[i] + b2[i[3:0]];
                            am_pre_v <= 1'b1;
                        end
                        for (i=0; i<16; i=i+1) acc[i] <= 32'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + pa_d5[i];
                    end
                end

                // Trigger single shared ReLU->BF16 encoder (16 cycles, -5,000 LUTs!)
                if (pq_v) begin
                    enc_v <= 1'b1; enc_l <= pq_l; enc_g <= pq_g; enc_i <= 4'd0;
                end else if (enc_v) begin
                    if (enc_l == 2'd0)
                        h1_vec[{enc_g[1:0], enc_i}] <= acc_to_bf16_relu(pq_val[enc_i], e_anc0);
                    else
                        h2_vec[{enc_g[0], enc_i}]   <= acc_to_bf16_relu(pq_val[enc_i], e_anc1);
                    if (enc_i == 4'd15) enc_v <= 1'b0;
                    else                enc_i <= enc_i + 4'd1;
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
                    reg signed [31:0] tv; reg [3:0] ti;
                    if (am1_val[1] > am1_val[0]) begin tv = am1_val[1]; ti = am1_idx[1]; end else begin tv = am1_val[0]; ti = am1_idx[0]; end
                    if (am1_val[2] > tv)         begin am2_val <= am1_val[2]; am2_idx <= am1_idx[2]; end else begin am2_val <= tv; am2_idx <= ti; end
                    l3_ready <= 1'b1;
                end

                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end
                if (l3_ready && !wb_aw_pend && !wb_w_pend) begin
                    hp0_wdata <= {am2_val, 28'd0, am2_idx};
                    hp0_awaddr <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                    hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                    wb_aw_pend <= 1'b1; wb_w_pend <= 1'b1;
                    l3_ready <= 1'b0;
                    imgs_done <= imgs_done + 32'd1;
                    if (imgs_done + 32'd1 >= n_imgs) more_imgs <= 1'b0;
                end
                if (!more_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 &&
                    !pq_v && !enc_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l3_ready) begin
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
                        8'h28: begin k0_max<=wdata_r[9:0]; k1_max<=wdata_r[19:10]; k2_max<=wdata_r[29:20]; end
                        8'h2C: begin g0_max<=wdata_r[7:0]; g1_max<=wdata_r[15:8]; end
                        8'h30: bias_idx    <= wdata_r[6:0];
                        8'h34: begin
                            if (bias_idx < 7'd64)      b0[bias_idx[5:0]] <= wdata_r;
                            else if (bias_idx < 7'd96) b1[bias_idx[4:0]] <= wdata_r;
                            else                       b2[bias_idx[3:0]] <= wdata_r;
                            bias_idx <= bias_idx + 7'd1;
                        end
                        8'h38: bpi_m1  <= wdata_r[7:0];
                        8'h3C: l2_base <= wdata_r[11:0];
                        8'h40: l3_base <= wdata_r[11:0];
                        8'h44: begin e_anc0<=wdata_r[7:0]; e_anc1<=wdata_r[15:8]; e_anc2<=wdata_r[23:16]; end
                        8'h0C: if (wdata_r[0]) begin
                            busy<=1; done<=0; err<=0; core_rst<=1; more_imgs<=(n_imgs != 32'd0);
                            hp1_araddr<=x_base; hp1_arid<=0;
                            hp1_arlen <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr<=y_base; hp0_awvalid<=0; hp0_wvalid<=0;
                            imgs_done<=0; cyc<=0; ar_inf<=0; b_out<=0;
                            dm_pend<=0; dm_sub<=0; dm_beat<=0; x_wr_idx<=0; pp_full<=0; wr_bank<=0; rd_bank<=0;
                            ph<=PH_IDLE; lay<=0; grp<=0; kt<=0; w_addr<=0; gap<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            pq_v<=0; enc_v<=0; enc_i<=0; am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            for (i=0; i<16; i=i+1) acc[i] <= 32'sd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00C9;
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
