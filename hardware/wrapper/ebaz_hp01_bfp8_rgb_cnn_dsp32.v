`default_nettype none
// Native 2-Layer 3x3 Conv2D + ReLU + MaxPool2x2 + FC BFP8 CNN Overlay
// Design ID: 32'hEBA2_00CC (3-channel RGB 28x28x3 TinyCNN, 32 DSP, 81/128 weight slots)
// Architecture (fixed streaming datapath, zero flattening!):
//   Input: 28x28x1 uint8 [0..127] (784 bytes = 98 x 64-bit HP1 DMA beats)
//   Conv1: 3x3(1->16, s=2, p=1) + ReLU + MaxPool2x2 -> 7x7x16  (588 cyc!)
//   Conv2: 3x3(16->16, s=1, p=1) + ReLU + MaxPool2x2 -> 3x3x16 (1,764 cyc!)
//   FC1:   144 -> 10 + argmax                                   (36 cyc!)
//   Total compute: ~2,420 cyc/img -> ~15 us @ 160 MHz / ~12 us @ 200 MHz!
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C2
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * 98)
//   0x24 (W): w_slot (0..127)
//   0x2C (W): {24'd0, sh2[3:0], sh1[3:0]}
//   0x30 (W): bias_idx (0..41)   0x34 (W): bias_data (24b signed, auto-inc)
//   0x80..0xBC (W): 16 x 32b weight words (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bfp8_rgb_cnn_dsp32 (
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
    // Weight BRAMs: 16 x (128 x 32b) -> 16 RAMB18E1! (slots 0..2=Conv1, 3..38=Conv2, 39..74=FC1)
    // -------------------------------------------------------------------------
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

    // Input image buffer (28x28=784 bytes packed as 98x64b -> 2-cycle/beat unpack?
    // Even simpler: 3 mirrored 1024x8b RAMB18E1s for 3-col parallel Conv1 read!)
    // DMA writes 8 bytes/beat into a 128-entry 64b staging buffer; we unpack 1 byte/cyc? No,
    // 4 bytes per beat-half -> store in 4x256x8b? Even cleaner: 28x28 stored as 28x32-byte padded!
    // Each row = 4 beats of 64b (28 bytes + 4 pad) or raw 784 bytes -> store in distributed reg?
    // Use 1 x 128x64b DMA ping-pong (RAMB36E1) and read 3 pixels via 3 byte-addressed 1024x8b?
    // Cleanest: unpack rx1 (8 bytes) over 4 cycles (2B/cyc? No, 8 cycles = 784 cyc < 2,420 compute cyc!)
    (* ram_style = "block" *) reg [7:0] x_c0 [0:4095];
    (* ram_style = "block" *) reg [7:0] x_c1 [0:4095];
    (* ram_style = "block" *) reg [7:0] x_c2 [0:4095];

    // Pooled feature maps (single-image, sequential layers)
    // p1: 7x7x16 = 49 x 4 groups of 4ch = 196 x 32b (1 RAMB18E1!)
    (* ram_style = "block" *) reg [31:0] p1_mem [0:255];
    // p2: 3x3x16 = 9 x 4 groups of 4ch = 36 x 32b (distributed RAM, tiny!)
    (* ram_style = "distributed" *) reg [31:0] p2_mem [0:63];

    // Biases: b1[0..15] (Conv1), b2[0..15] (Conv2), b3[0..9] (FC1)
    (* ram_style = "distributed" *) reg signed [23:0] b1 [0:15];
    (* ram_style = "distributed" *) reg signed [23:0] b2 [0:15];
    (* ram_style = "distributed" *) reg signed [23:0] b3 [0:9];

    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [3:0]  sh1=4'd9, sh2=4'd10;
    reg [5:0]  bias_idx=0;

    reg        busy=0, done=0, err=0, core_rst=0, more_imgs=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // Input loader state: DMA -> 64b beat reg -> unpack 1 byte/cyc into x_c0/1/2 (784 cyc/img)
    reg [63:0] dm_word=0;
    reg [2:0]  dm_byte=0;
    reg        dm_pend=0;
    reg [8:0]  dm_beat_cnt=0;
    reg [9:0]  x_wr_addr=0;
    reg [1:0]  x_ch=0;
    reg        img_ready=0;

    // Compute FSM
    localparam PH_IDLE=3'd0, PH_C1=3'd1, PH_C2=3'd2, PH_FC=3'd3, PH_WAIT=3'd4;
    reg [2:0]  ph=PH_IDLE, next_ph=PH_IDLE;
    reg [3:0]  gap=0;

    // Loop indices
    reg [3:0]  oy=0, ox=0;        // Conv1: 0..13, Conv2: 0..6
    reg [1:0]  ic=0, dr=0, dc=0, cg=0;  // Conv1: ic=0..2, dr=0..2; Conv2: dr=0..2, dc=0..2, cg=0..3
    reg [5:0]  fc_k=0;            // FC1: 0..35

    // Coordinate math for Conv1 (s=2, p=1) and Conv2 (s=1, p=1)
    wire signed [5:0] c1_ry = $signed({2'd0, oy}) * 6'sd2 + $signed({4'd0, dr}) - 6'sd1;
    wire signed [5:0] c1_rx0 = $signed({2'd0, ox}) * 6'sd2 - 6'sd1;
    wire signed [5:0] c1_rx1 = $signed({2'd0, ox}) * 6'sd2;
    wire signed [5:0] c1_rx2 = $signed({2'd0, ox}) * 6'sd2 + 6'sd1;
    wire c1_v0 = (c1_ry >= 0) && (c1_ry < 28) && (c1_rx0 >= 0) && (c1_rx0 < 28);
    wire c1_v1 = (c1_ry >= 0) && (c1_ry < 28) && (c1_rx1 >= 0) && (c1_rx1 < 28);
    wire c1_v2 = (c1_ry >= 0) && (c1_ry < 28) && (c1_rx2 >= 0) && (c1_rx2 < 28);
    wire [9:0] c1_row_base = c1_ry[4:0] * 10'd28;
    wire [9:0] c1_a0 = c1_v0 ? (c1_row_base + {5'd0, c1_rx0[4:0]}) : 10'd0;
    wire [9:0] c1_a1 = c1_v1 ? (c1_row_base + {5'd0, c1_rx1[4:0]}) : 10'd0;
    wire [9:0] c1_a2 = c1_v2 ? (c1_row_base + {5'd0, c1_rx2[4:0]}) : 10'd0;

    wire signed [4:0] c2_ry = $signed({1'd0, oy}) + $signed({3'd0, dr}) - 5'sd1;
    wire signed [4:0] c2_rx = $signed({1'd0, ox}) + $signed({3'd0, dc}) - 5'sd1;
    wire c2_v = (c2_ry >= 0) && (c2_ry < 7) && (c2_rx >= 0) && (c2_rx < 7);
    wire [5:0] c2_pix = c2_ry[2:0] * 6'd7 + {3'd0, c2_rx[2:0]};
    wire [7:0] p1_raddr = c2_v ? {c2_pix, cg} : 8'd0;

    wire [6:0] c1_slot = {3'd0, ic, 2'd0} - {5'd0, ic} + {5'd0, dr}; // ic*3 + dr (0..8)
    wire [6:0] c2_slot = 7'd9 + (dr * 7'd12) + (dc * 7'd4) + {5'd0, cg};
    assign eff_w_addr = (ph == PH_C1) ? c1_slot :
                        (ph == PH_C2) ? c2_slot :
                        (7'd45 + {1'd0, fc_k});

    wire is_last_kt = (ph == PH_C1) ? (ic == 2'd2 && dr == 2'd2) :
                      (ph == PH_C2) ? (dr == 2'd2 && dc == 2'd2 && cg == 2'd3) :
                                      (fc_k == 6'd35);

    // 5-cycle datapath alignment: 1 (BRAM rd) + 4 (dot4x16_sm_dsp32)
    reg [7:0]  x0_q=0, x1_q=0, x2_q=0;
    reg [31:0] p1_q=0, p2_q=0;
    reg        c1_v0_d1=0, c1_v1_d1=0, c1_v2_d1=0, c2_v_d1=0;
    reg [1:0]  t_d1=0, t_d2=0, t_d3=0, t_d4=0, t_d5=0; // 0=C1, 1=C2, 2=FC
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;
    reg [3:0]  oy_d1=0, oy_d2=0, oy_d3=0, oy_d4=0, oy_d5=0;
    reg [3:0]  ox_d1=0, ox_d2=0, ox_d3=0, ox_d4=0, ox_d5=0;

    wire [511:0] w_sm = {
        wrd[15], wrd[14], wrd[13], wrd[12], wrd[11], wrd[10], wrd[9],  wrd[8],
        wrd[7],  wrd[6],  wrd[5],  wrd[4],  wrd[3],  wrd[2],  wrd[1],  wrd[0]
    };

    wire [31:0] x_c1_vec = {8'd0, c1_v2_d1 ? x2_q : 8'd0, c1_v1_d1 ? x1_q : 8'd0, c1_v0_d1 ? x0_q : 8'd0};
    wire [31:0] x_c2_vec = c2_v_d1 ? p1_q : 32'd0;
    wire [31:0] x_vec = (t_d1 == 2'd0) ? x_c1_vec : ((t_d1 == 2'd1) ? x_c2_vec : p2_q);
    wire [27:0] x_mag = {x_vec[30:24], x_vec[22:16], x_vec[14:8], x_vec[6:0]};

    wire signed [17:0] sum_q [0:15];
    bfp8_dot4x16_sm_dsp32 u_dot (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x_mag), .x_sgn(4'd0),
        .sum0(sum_q[0]),   .sum1(sum_q[1]),   .sum2(sum_q[2]),   .sum3(sum_q[3]),
        .sum4(sum_q[4]),   .sum5(sum_q[5]),   .sum6(sum_q[6]),   .sum7(sum_q[7]),
        .sum8(sum_q[8]),   .sum9(sum_q[9]),   .sum10(sum_q[10]), .sum11(sum_q[11]),
        .sum12(sum_q[12]), .sum13(sum_q[13]), .sum14(sum_q[14]), .sum15(sum_q[15])
    );

    reg signed [23:0] acc [0:15];
    reg               pq_v=0;
    reg [1:0]         pq_t=0;
    reg [3:0]         pq_oy=0, pq_ox=0;
    reg signed [23:0] pq_val [0:15];

    // On-the-fly MaxPool2x2 scratch buffers (16 channels!)
    // p1_max[7 cols x 16ch], p2_max[3 cols x 16ch] -> write to p1_mem / p2_mem on odd oy, odd ox!
    reg [7:0]         pool_ch [0:15];
    reg               pool_v=0;
    reg [1:0]         pool_t=0;
    reg [3:0]         pool_oy=0, pool_ox=0;
    reg               pool_wr_p1=0, pool_wr_p2=0;
    reg [5:0]         pool_pix=0;
    reg [1:0]         pool_cg=0;
    reg [7:0]         p1_buf [0:6][0:15];  // holds max across 2x2 tile for current row-pair
    reg [7:0]         p2_buf [0:2][0:15];
    reg               p1_dr_v=0, p2_dr_v=0;
    reg [1:0]         p1_dr_cg=0, p2_dr_cg=0;
    reg [2:0]         p1_dr_x=0, p1_dr_y=0, p2_dr_x=0, p2_dr_y=0;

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

    // Single-image sequential DMA load: accept beat when !dm_pend and !img_ready
    assign hp1_rready = !dm_pend && !img_ready && busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    wire [7:0] dm_b = dm_word[7:0];

    integer i, j;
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
            dm_word<=0; dm_byte<=0; dm_pend<=0; dm_beat_cnt<=0; x_wr_addr<=0; x_ch<=0; img_ready<=0;
            ph<=PH_IDLE; next_ph<=PH_IDLE; gap<=0;
            oy<=0; ox<=0; ic<=0; dr<=0; dc<=0; cg<=0; fc_k<=0;
            c1_v0_d1<=0; c1_v1_d1<=0; c1_v2_d1<=0; c2_v_d1<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            t_d1<=0; t_d2<=0; t_d3<=0; t_d4<=0; t_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; pool_v<=0; p1_dr_v<=0; p2_dr_v<=0;
            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
            wb_aw_pend<=0; wb_w_pend<=0;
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

                // DMA -> x_c0/1/2 unpack (1 byte/cyc, 784 cyc/img)
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    dm_word <= hp1_rdata;
                    dm_byte <= 3'd0;
                    dm_pend <= 1'b1;
                end else if (dm_pend) begin
                    x_c0[{x_ch, x_wr_addr}] <= dm_b;
                    x_c1[{x_ch, x_wr_addr}] <= dm_b;
                    x_c2[{x_ch, x_wr_addr}] <= dm_b;
                    dm_word <= {8'd0, dm_word[63:8]};
                    if (dm_byte == 3'd7) begin
                        dm_pend <= 1'b0;
                        if (dm_beat_cnt == 9'd293) begin
                            dm_beat_cnt <= 9'd0;
                            x_wr_addr   <= 10'd0;
                            x_ch        <= 2'd0;
                            img_ready   <= 1'b1;
                        end else begin
                            dm_beat_cnt <= dm_beat_cnt + 9'd1;
                            if (x_wr_addr == 10'd783) begin x_wr_addr <= 10'd0; x_ch <= x_ch + 2'd1; end
                            else                            x_wr_addr <= x_wr_addr + 10'd1;
                        end
                    end else begin
                        dm_byte <= dm_byte + 3'd1;
                        if (x_wr_addr == 10'd783) begin x_wr_addr <= 10'd0; x_ch <= x_ch + 2'd1; end
                        else                            x_wr_addr <= x_wr_addr + 10'd1;
                    end
                end

                // BRAM reads (aligned to d1)
                x0_q <= x_c0[{ic, c1_a0}];
                x1_q <= x_c1[{ic, c1_a1}];
                x2_q <= x_c2[{ic, c1_a2}];
                p1_q <= p1_mem[p1_raddr];
                p2_q <= p2_mem[fc_k];

                // Compute FSM
                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (img_ready && more_imgs) begin
                        oy<=0; ox<=0; ic<=0; dr<=0; dc<=0; cg<=0; fc_k<=0;
                        ph <= PH_C1;
                    end
                    PH_C1: begin
                        v_d1 <= 1'b1; t_d1 <= 2'd0; e_d1 <= is_last_kt;
                        oy_d1 <= oy; ox_d1 <= ox;
                        c1_v0_d1 <= c1_v0; c1_v1_d1 <= c1_v1; c1_v2_d1 <= c1_v2;
                        if (dr == 2'd2) begin
                            dr <= 2'd0;
                            if (ic == 2'd2) begin
                                ic <= 2'd0;
                                if (ox == 4'd13) begin
                                    ox <= 4'd0;
                                    if (oy == 4'd13) begin
                                        oy <= 4'd0;
                                        img_ready <= 1'b0;
                                        gap <= 4'd14; next_ph <= PH_C2; ph <= PH_WAIT;
                                    end else oy <= oy + 4'd1;
                                end else ox <= ox + 4'd1;
                            end else ic <= ic + 2'd1;
                        end else dr <= dr + 2'd1;
                    end
                    PH_C2: begin
                        v_d1 <= 1'b1; t_d1 <= 2'd1; e_d1 <= is_last_kt;
                        oy_d1 <= oy; ox_d1 <= ox;
                        c2_v_d1 <= c2_v;
                        if (cg == 2'd3) begin
                            cg <= 2'd0;
                            if (dc == 2'd2) begin
                                dc <= 2'd0;
                                if (dr == 2'd2) begin
                                    dr <= 2'd0;
                                    if (ox == 4'd6) begin
                                        ox <= 4'd0;
                                        if (oy == 4'd6) begin
                                            oy <= 4'd0;
                                            gap <= 4'd14; next_ph <= PH_FC; ph <= PH_WAIT;
                                        end else oy <= oy + 4'd1;
                                    end else ox <= ox + 4'd1;
                                end else dr <= dr + 2'd1;
                            end else dc <= dc + 2'd1;
                        end else cg <= cg + 2'd1;
                    end
                    PH_FC: begin
                        v_d1 <= 1'b1; t_d1 <= 2'd2; e_d1 <= is_last_kt;
                        if (fc_k == 6'd35) begin
                            fc_k <= 6'd0;
                            ph <= PH_IDLE;
                        end else fc_k <= fc_k + 6'd1;
                    end
                    PH_WAIT: if (gap == 4'd0) ph <= next_ph; else gap <= gap - 4'd1;
                    default: ph <= PH_IDLE;
                endcase

                v_d2 <= v_d1; t_d2 <= t_d1; e_d2 <= e_d1; oy_d2 <= oy_d1; ox_d2 <= ox_d1;
                v_d3 <= v_d2; t_d3 <= t_d2; e_d3 <= e_d2; oy_d3 <= oy_d2; ox_d3 <= ox_d2;
                v_d4 <= v_d3; t_d4 <= t_d3; e_d4 <= e_d3; oy_d4 <= oy_d3; ox_d4 <= ox_d3;
                v_d5 <= v_d4; t_d5 <= t_d4; e_d5 <= e_d4; oy_d5 <= oy_d4; ox_d5 <= ox_d4;

                pq_v <= 1'b0; am_pre_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        if (t_d5 == 2'd0) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b1[i[3:0]];
                            pq_v <= 1'b1; pq_t <= 2'd0; pq_oy <= oy_d5; pq_ox <= ox_d5;
                        end else if (t_d5 == 2'd1) begin
                            for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b2[i[3:0]];
                            pq_v <= 1'b1; pq_t <= 2'd1; pq_oy <= oy_d5; pq_ox <= ox_d5;
                        end else begin
                            for (i=0; i<10; i=i+1) l3_reg[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b3[i[3:0]];
                            am_pre_v <= 1'b1;
                        end
                        for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                // ReLU + on-the-fly MaxPool2x2 update
                if (pq_v) begin : b_pool
                    reg [7:0] rv;
                    if (pq_t == 2'd0) begin
                        for (i=0; i<16; i=i+1) begin
                            rv = relu_q8(pq_val[i], sh1);
                            if (pq_oy[0] == 1'b0 && pq_ox[0] == 1'b0) p1_buf[pq_ox[3:1]][i] <= rv;
                            else if (rv > p1_buf[pq_ox[3:1]][i])      p1_buf[pq_ox[3:1]][i] <= rv;
                        end
                        if (pq_oy[0] == 1'b1 && pq_ox[0] == 1'b1) begin
                            p1_dr_v <= 1'b1; p1_dr_cg <= 2'd0;
                            p1_dr_y <= pq_oy[3:1]; p1_dr_x <= pq_ox[3:1];
                        end
                    end else if (pq_oy < 4'd6 && pq_ox < 4'd6) begin
                        for (i=0; i<16; i=i+1) begin
                            rv = relu_q8(pq_val[i], sh2);
                            if (pq_oy[0] == 1'b0 && pq_ox[0] == 1'b0) p2_buf[pq_ox[2:1]][i] <= rv;
                            else if (rv > p2_buf[pq_ox[2:1]][i])      p2_buf[pq_ox[2:1]][i] <= rv;
                        end
                        if (pq_oy[0] == 1'b1 && pq_ox[0] == 1'b1) begin
                            p2_dr_v <= 1'b1; p2_dr_cg <= 2'd0;
                            p2_dr_y <= pq_oy[2:1]; p2_dr_x <= pq_ox[2:1];
                        end
                    end
                end

                // Drain pooled 2x2 tile (16 bytes -> 4 x 32b words in 4 cycles!)
                if (p1_dr_v) begin
                    p1_mem[{(p1_dr_y * 6'd7 + {3'd0, p1_dr_x}), p1_dr_cg}] <= {
                        p1_buf[p1_dr_x][{p1_dr_cg, 2'd3}],
                        p1_buf[p1_dr_x][{p1_dr_cg, 2'd2}],
                        p1_buf[p1_dr_x][{p1_dr_cg, 2'd1}],
                        p1_buf[p1_dr_x][{p1_dr_cg, 2'd0}]
                    };
                    if (p1_dr_cg == 2'd3) p1_dr_v <= 1'b0;
                    else                  p1_dr_cg <= p1_dr_cg + 2'd1;
                end
                if (p2_dr_v) begin
                    p2_mem[{(p2_dr_y * 4'd3 + {1'd0, p2_dr_x}), p2_dr_cg}] <= {
                        p2_buf[p2_dr_x][{p2_dr_cg, 2'd3}],
                        p2_buf[p2_dr_x][{p2_dr_cg, 2'd2}],
                        p2_buf[p2_dr_x][{p2_dr_cg, 2'd1}],
                        p2_buf[p2_dr_x][{p2_dr_cg, 2'd0}]
                    };
                    if (p2_dr_cg == 2'd3) p2_dr_v <= 1'b0;
                    else                  p2_dr_cg <= p2_dr_cg + 2'd1;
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
                    !pq_v && !p1_dr_v && !p2_dr_v && !am_pre_v && !am0_v && !am1_v && !am2_v && !l3_ready) begin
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
                        8'h2C: begin sh1 <= wdata_r[3:0]; sh2 <= wdata_r[7:4]; end
                        8'h30: bias_idx    <= wdata_r[5:0];
                        8'h34: begin
                            if (bias_idx < 6'd16)      b1[bias_idx[3:0]] <= wdata_r[23:0];
                            else if (bias_idx < 6'd32) b2[bias_idx[3:0]] <= wdata_r[23:0];
                            else                       b3[bias_idx[3:0]] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 6'd1;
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
                            dm_pend <= 1'b0; dm_byte <= 3'd0; dm_beat_cnt <= 9'd0; x_wr_addr <= 10'd0; x_ch <= 2'd0; img_ready <= 1'b0;
                            ph <= PH_IDLE; next_ph <= PH_IDLE; gap <= 4'd0;
                            oy<=0; ox<=0; ic<=0; dr<=0; dc<=0; cg<=0; fc_k<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
                            pq_v<=0; p1_dr_v<=0; p2_dr_v<=0;
                            am_pre_v<=0; am0_v<=0; am1_v<=0; am2_v<=0; l3_ready<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00CC;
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
