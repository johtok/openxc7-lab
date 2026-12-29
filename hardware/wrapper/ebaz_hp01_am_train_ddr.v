`default_nettype none
// 16-lane DDR3-Weight-Streaming Amaranth Trainer (0xEBA2_00D3)
//   - Breaks XC7Z010 270 KB BRAM limit! Trains ANY n_hid = 16 * n_grp (up to 256 -> 406 KB Q8.8!)
//   - HP1 (64b read):  streams input samples (99 x 64b beats = 784 B pixels + 8 B label)
//   - HP0 (64b R/W):   streams W1 tiles (25,088 B = 3,136 x 64b beats = 196 x 16-beat bursts!)
// GP0 Register Map:
//   0x00 (R): ID = 32'hEBA2_00D3
//   0x04 (W): x_base (DDR3 phys)      0x08 (W): n_samples
//   0x0C (W): {29'd0, b_clr, train_en, start}
//   0x10 (R): {29'd0, err, done, busy}
//   0x14 (R): cyc                     0x18 (R): correct_count
//   0x1C (R): samples_done
//   0x20 (W): w1_base (DDR3 phys, tiled: n_grp x 784 x 4 x 64b = n_grp x 25,088 B)
//   0x24 (W): n_grp (1..16 -> n_hid = 16..256)
//   0x28 (W): w2_idx (0..2559)        0x2C (W): w2_data[15:0] (auto-inc w2_idx; addr==0 clears b1/b2)
//   0x30 (R): tile_reads              0x34 (R): tile_writes
module ebaz_hp01_am_train_ddr (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    localparam [31:0] TILE_BYTES = 32'd25088; // 16 lanes * 784 * 2 B = 0x6200
    localparam [11:0] TILE_BEATS = 12'd3136;  // 784 * 4 = 196 * 16 beats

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

    // HP0 (64b R/W for W1 tiles)
    wire        hp0_arready, hp0_rvalid, hp0_rlast;
    wire [63:0] hp0_rdata;
    wire [1:0]  hp0_rresp;
    reg         hp0_arvalid = 1'b0;
    reg  [31:0] hp0_araddr  = 32'd0;
    wire        hp0_rready;

    wire        hp0_awready, hp0_wready, hp0_bvalid;
    wire [1:0]  hp0_bresp;
    reg         hp0_awvalid = 1'b0;
    reg  [31:0] hp0_awaddr  = 32'd0;
    reg         hp0_wvalid  = 1'b0;
    reg         hp0_wlast   = 1'b0;
    reg  [63:0] hp0_wdata   = 64'd0;

    // HP1 (64b R for x samples)
    wire        hp1_arready, hp1_rvalid, hp1_rlast;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    reg         hp1_arvalid = 1'b0;
    reg  [31:0] hp1_araddr  = 32'd0;
    reg  [3:0]  hp1_arlen   = 4'd15;
    wire        hp1_rready;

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
        // HP0 R/W for W1 tile streaming
        .SAXIHP0ACLK(fclk0_buf),
        .SAXIHP0ARID(6'd0), .SAXIHP0ARADDR(hp0_araddr), .SAXIHP0ARLEN(4'd15),
        .SAXIHP0ARSIZE(3'd3), .SAXIHP0ARBURST(2'b01), .SAXIHP0ARLOCK(2'b00),
        .SAXIHP0ARCACHE(4'b0011), .SAXIHP0ARPROT(3'b000), .SAXIHP0ARQOS(4'd0),
        .SAXIHP0ARVALID(hp0_arvalid), .SAXIHP0ARREADY(hp0_arready),
        .SAXIHP0RDATA(hp0_rdata), .SAXIHP0RRESP(hp0_rresp),
        .SAXIHP0RLAST(hp0_rlast), .SAXIHP0RVALID(hp0_rvalid), .SAXIHP0RREADY(hp0_rready),
        .SAXIHP0AWID(6'd0), .SAXIHP0AWADDR(hp0_awaddr), .SAXIHP0AWLEN(4'd15),
        .SAXIHP0AWSIZE(3'd3), .SAXIHP0AWBURST(2'b01), .SAXIHP0AWLOCK(2'b00),
        .SAXIHP0AWCACHE(4'b0011), .SAXIHP0AWPROT(3'b000), .SAXIHP0AWQOS(4'd0),
        .SAXIHP0AWVALID(hp0_awvalid), .SAXIHP0AWREADY(hp0_awready),
        .SAXIHP0WID(6'd0), .SAXIHP0WDATA(hp0_wdata), .SAXIHP0WSTRB(8'hFF),
        .SAXIHP0WLAST(hp0_wlast), .SAXIHP0WVALID(hp0_wvalid), .SAXIHP0WREADY(hp0_wready),
        .SAXIHP0BREADY(1'b1), .SAXIHP0BVALID(hp0_bvalid), .SAXIHP0BRESP(hp0_bresp),
        // HP1 R for x samples
        .SAXIHP1ACLK(fclk0_buf),
        .SAXIHP1ARID(6'd0), .SAXIHP1ARADDR(hp1_araddr), .SAXIHP1ARLEN(hp1_arlen),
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

    reg        tr_start = 1'b0, tr_train_en = 1'b1, tr_b_clear = 1'b0;
    reg [3:0]  tr_label = 4'd0;
    reg [4:0]  n_grp_cfg = 5'd16;
    reg        x8_we = 1'b0;
    reg [6:0]  x8_addr = 7'd0;
    reg [63:0] x8_data = 64'd0;
    reg        w1_dma_we = 1'b0;
    reg [1:0]  w1_dma_q = 2'd0;
    reg [9:0]  w1_dma_addr = 10'd0;
    reg [63:0] w1_dma_wdata = 64'd0;
    reg [9:0]  w1_dma_raddr = 10'd0;
    wire [63:0] w1_dma_rdata;
    reg        w2_we = 1'b0;
    reg [11:0] w2_idx = 12'd0;
    reg [15:0] w2_data = 16'd0;
    wire       dma_req, dma_wr;
    wire [3:0] dma_grp;
    reg        dma_done = 1'b0;
    wire       tr_done;
    wire [3:0] tr_pred;

    ebaz_train_ddr_core u_core (
        .clk(fclk0_buf), .rst(~aresetn),
        .start(tr_start), .train_en(tr_train_en), .label(tr_label),
        .n_grp_cfg(n_grp_cfg), .b_clear(tr_b_clear),
        .x8_we(x8_we), .x8_waddr(x8_addr), .x8_wdata(x8_data),
        .dma_req(dma_req), .dma_wr(dma_wr), .dma_grp(dma_grp), .dma_done(dma_done),
        .w1_dma_we(w1_dma_we), .w1_dma_q(w1_dma_q), .w1_dma_addr(w1_dma_addr), .w1_dma_wdata(w1_dma_wdata),
        .w1_dma_raddr(w1_dma_raddr), .w1_dma_rdata(w1_dma_rdata),
        .w2_init_we(w2_we), .w2_init_addr(w2_idx), .w2_init_data(w2_data),
        .done(tr_done), .pred(tr_pred)
    );

    reg [31:0] x_base = 32'd0, w1_base = 32'd0, n_samples = 32'd0;
    reg [31:0] beats_left = 32'd0, samples_done = 32'd0, correct_cnt = 32'd0, cyc = 32'd0;
    reg [31:0] tile_reads = 32'd0, tile_writes = 32'd0;
    reg        busy = 1'b0, done = 1'b0, err = 1'b0;
    reg [3:0]  ar_inf = 4'd0;
    reg [6:0]  dm_beat = 7'd0;
    reg        core_busy = 1'b0, smp_ready = 1'b0;

    // HP0 tile DMA FSM (strictly one 16-beat burst at a time -> rock-solid, zero races!)
    localparam [2:0] TD_IDLE=0, TD_RAR=1, TD_RDAT=2, TD_WPRE=3, TD_WAW=4, TD_WDAT=5, TD_WB=6;
    reg [2:0]  td_st = TD_IDLE;
    reg [11:0] td_beat = 12'd0;
    reg [3:0]  td_burst_i = 4'd0;
    reg [31:0] td_addr = 32'd0;
    reg [1:0]  td_rq = 2'd0;
    reg [9:0]  td_rk = 10'd0;

    assign hp0_rready = (td_st == TD_RDAT);
    assign hp1_rready = busy && !smp_ready && !core_busy;
    wire rx1      = hp1_rvalid && hp1_rready;
    wire ar1_fire = hp1_arvalid && hp1_arready;

    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;
    reg        aw_seen = 1'b0, w_seen = 1'b0;

    // TILE_BYTES = 25088 = 16384 + 8192 + 512 = (1<<14) + (1<<13) + (1<<9)
    wire [31:0] grp_off = ({28'd0, dma_grp} << 14) + ({28'd0, dma_grp} << 13) + ({28'd0, dma_grp} << 9);

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp0_arvalid<=0; hp0_araddr<=0; hp0_awvalid<=0; hp0_awaddr<=0;
            hp0_wvalid<=0; hp0_wlast<=0; hp0_wdata<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arlen<=4'd15;
            tr_start<=0; tr_b_clear<=0; x8_we<=0; w1_dma_we<=0; w2_we<=0; dma_done<=0;
            busy<=0; done<=0; err<=0; core_busy<=0; smp_ready<=0;
            beats_left<=0; samples_done<=0; correct_cnt<=0; cyc<=0; ar_inf<=0; dm_beat<=0;
            tile_reads<=0; tile_writes<=0;
            td_st<=TD_IDLE; td_beat<=0; td_burst_i<=0; td_addr<=0; td_rq<=0; td_rk<=0;
            w1_dma_q<=0; w1_dma_addr<=0; w1_dma_raddr<=0; w2_idx<=0;
        end else begin
            tr_start <= 1'b0;
            tr_b_clear <= 1'b0;
            x8_we <= 1'b0;
            w1_dma_we <= 1'b0;
            w2_we <= 1'b0;
            dma_done <= 1'b0;
            if (w2_we) w2_idx <= w2_idx + 12'd1;

            // HP0 W1 tile DMA FSM
            case (td_st)
                TD_IDLE: if (dma_req) begin
                    td_addr <= w1_base + grp_off;
                    td_beat <= 12'd0;
                    td_burst_i <= 4'd0;
                    td_rk <= 10'd0;
                    td_rq <= 2'd0;
                    w1_dma_raddr <= 10'd0;
                    w1_dma_q <= 2'd0;
                    if (dma_wr) begin
                        tile_writes <= tile_writes + 32'd1;
                        td_st <= TD_WPRE; // 1 cycle BRAM sync read latency
                    end else begin
                        tile_reads <= tile_reads + 32'd1;
                        hp0_araddr <= w1_base + grp_off;
                        hp0_arvalid <= 1'b1;
                        td_st <= TD_RAR;
                    end
                end
                TD_RAR: if (hp0_arvalid && hp0_arready) begin
                    hp0_arvalid <= 1'b0;
                    td_burst_i <= 4'd0;
                    td_st <= TD_RDAT;
                end
                TD_RDAT: if (hp0_rvalid) begin
                    if (hp0_rresp != 2'b00) err <= 1'b1;
                    w1_dma_we    <= 1'b1;
                    w1_dma_q     <= td_rq;
                    w1_dma_addr  <= td_rk;
                    w1_dma_wdata <= hp0_rdata;
                    if (td_rq == 2'd3) begin
                        td_rq <= 2'd0;
                        td_rk <= td_rk + 10'd1;
                    end else begin
                        td_rq <= td_rq + 2'd1;
                    end
                    td_beat <= td_beat + 12'd1;
                    if (hp0_rlast) begin
                        if (td_beat + 12'd1 >= TILE_BEATS) begin
                            dma_done <= 1'b1;
                            td_st <= TD_IDLE;
                        end else begin
                            hp0_araddr <= td_addr + 32'd128;
                            td_addr <= td_addr + 32'd128;
                            hp0_arvalid <= 1'b1;
                            td_st <= TD_RAR;
                        end
                    end
                end
                TD_WPRE: begin
                    // BRAM output now valid for (w1_dma_raddr=td_rk, w1_dma_q=td_rq)
                    hp0_awaddr  <= td_addr;
                    hp0_awvalid <= 1'b1;
                    td_burst_i  <= 4'd0;
                    td_st <= TD_WAW;
                end
                TD_WAW: if (hp0_awvalid && hp0_awready) begin
                    hp0_awvalid <= 1'b0;
                    hp0_wdata   <= w1_dma_rdata;
                    hp0_wlast   <= 1'b0;
                    hp0_wvalid  <= 1'b1;
                    // Advance read address for next beat immediately
                    if (td_rq == 2'd3) begin
                        td_rq <= 2'd0;
                        td_rk <= td_rk + 10'd1;
                        w1_dma_raddr <= td_rk + 10'd1;
                        w1_dma_q <= 2'd0;
                    end else begin
                        td_rq <= td_rq + 2'd1;
                        w1_dma_q <= td_rq + 2'd1;
                    end
                    td_st <= TD_WDAT;
                end
                TD_WDAT: if (hp0_wvalid && hp0_wready) begin
                    td_beat <= td_beat + 12'd1;
                    if (td_burst_i == 4'd15) begin
                        hp0_wvalid <= 1'b0;
                        hp0_wlast  <= 1'b0;
                        td_st <= TD_WB;
                    end else begin
                        td_burst_i <= td_burst_i + 4'd1;
                        hp0_wdata  <= w1_dma_rdata;
                        hp0_wlast  <= (td_burst_i == 4'd14);
                        if (td_rq == 2'd3) begin
                            td_rq <= 2'd0;
                            td_rk <= td_rk + 10'd1;
                            w1_dma_raddr <= td_rk + 10'd1;
                            w1_dma_q <= 2'd0;
                        end else begin
                            td_rq <= td_rq + 2'd1;
                            w1_dma_q <= td_rq + 2'd1;
                        end
                    end
                end
                TD_WB: if (hp0_bvalid) begin
                    if (hp0_bresp != 2'b00) err <= 1'b1;
                    if (td_beat >= TILE_BEATS) begin
                        dma_done <= 1'b1;
                        td_st <= TD_IDLE;
                    end else begin
                        td_addr <= td_addr + 32'd128;
                        hp0_awaddr <= td_addr + 32'd128;
                        hp0_awvalid <= 1'b1;
                        td_burst_i <= 4'd0;
                        td_st <= TD_WAW;
                    end
                end
                default: td_st <= TD_IDLE;
            endcase

            // HP1 x sample streaming & outer loop
            if (busy) begin
                cyc <= cyc + 32'd1;
                case ({ar1_fire, rx1 && hp1_rlast})
                    2'b10: ar_inf <= ar_inf + 4'd1;
                    2'b01: if (ar_inf > 4'd0) ar_inf <= ar_inf - 4'd1;
                    default: ;
                endcase
                if (ar1_fire) begin
                    hp1_araddr <= hp1_araddr + ((hp1_arlen + 32'd1) << 3);
                    beats_left <= beats_left - (hp1_arlen + 32'd1);
                    if (beats_left <= (hp1_arlen + 32'd1) || (ar_inf + ((rx1 && hp1_rlast) ? 4'd0 : 4'd1)) >= 4'd2)
                        hp1_arvalid <= 1'b0;
                end else if (!hp1_arvalid && beats_left > 32'd0 && ar_inf < 4'd2) begin
                    hp1_arlen   <= (beats_left > 32'd16) ? 4'd15 : (beats_left[3:0] - 4'd1);
                    hp1_arvalid <= 1'b1;
                end

                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    if (dm_beat == 7'd98) begin
                        tr_label  <= hp1_rdata[3:0];
                        dm_beat   <= 7'd0;
                        smp_ready <= 1'b1;
                    end else begin
                        x8_we   <= 1'b1;
                        x8_addr <= dm_beat;
                        x8_data <= hp1_rdata;
                        dm_beat <= dm_beat + 7'd1;
                    end
                end

                if (smp_ready && !core_busy && samples_done < n_samples) begin
                    tr_start  <= 1'b1;
                    core_busy <= 1'b1;
                    smp_ready <= 1'b0;
                end

                if (core_busy && tr_done) begin
                    core_busy    <= 1'b0;
                    samples_done <= samples_done + 32'd1;
                    if (tr_pred == tr_label) correct_cnt <= correct_cnt + 32'd1;
                    if (samples_done + 32'd1 >= n_samples) begin
                        busy <= 1'b0;
                        done <= 1'b1;
                        hp1_arvalid <= 1'b0;
                    end
                end
            end

            // GP0 CSR slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: x_base    <= wdata_r;
                    8'h08: n_samples <= wdata_r;
                    8'h0C: begin
                        if (wdata_r[2]) tr_b_clear <= 1'b1;
                        if (wdata_r[0]) begin
                            tr_train_en  <= wdata_r[1];
                            busy         <= 1'b1;
                            done         <= 1'b0;
                            err          <= 1'b0;
                            core_busy    <= 1'b0;
                            smp_ready    <= 1'b0;
                            dm_beat      <= 7'd0;
                            samples_done <= 32'd0;
                            correct_cnt  <= 32'd0;
                            cyc          <= 32'd0;
                            tile_reads   <= 32'd0;
                            tile_writes  <= 32'd0;
                            ar_inf       <= 4'd0;
                            hp1_araddr   <= x_base;
                            beats_left   <= (n_samples << 6) + (n_samples << 5) + (n_samples << 1) + n_samples;
                            hp1_arlen    <= 4'd15;
                            hp1_arvalid  <= (n_samples != 32'd0);
                        end
                    end
                    8'h20: w1_base   <= wdata_r;
                    8'h24: n_grp_cfg <= wdata_r[4:0];
                    8'h28: w2_idx    <= wdata_r[11:0];
                    8'h2C: begin w2_we <= 1'b1; w2_data <= wdata_r[15:0]; end
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00D3;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= correct_cnt;
                    8'h1C: gp0_rdata <= samples_done;
                    8'h30: gp0_rdata <= tile_reads;
                    8'h34: gp0_rdata <= tile_writes;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
