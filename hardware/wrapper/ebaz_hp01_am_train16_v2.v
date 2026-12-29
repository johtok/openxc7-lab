`default_nettype none
// 16-lane pipelined-TDP Amaranth MNIST 784->32->10 Trainer v2 (0xEBA2_00D1)
//   - Autonomous multi-sample epoch DMA over PS7 HP1 (zero GP0 input loading!)
//   - Sample format in DDR3: 99 x 64b beats (792 B) = 98 beats (784 u8 pixels) + 1 beat ({56'd0, label[7:0]})
//   - Auto-resets b1/b2 biases on w2_init_we && w2_init_addr==0 (zero stale bias across runs!)
//   - 2-stage pipelined FWD1 + UPD1 + 1-cyc/k UPD2 for 100 MHz!
// GP0 Register Map:
//   0x00 (R): ID = 32'hEBA2_00D1
//   0x04 (W): x_base (DDR3 phys addr)      0x08 (W): n_samples
//   0x0C (W): {30'd0, train_en, start}
//   0x10 (R): {29'd0, err, done, busy}
//   0x14 (R): cyc                          0x18 (R): correct_count (eval!)
//   0x1C (R): samples_done
//   0x20 (W): {12'd0, lane[3:0], addr[15:0]}  0x24 (W): w1_data[15:0] (auto-inc addr)
//   0x28 (W): w2_idx (0..319)                 0x2C (W): w2_data[15:0] (auto-inc w2_idx)
module ebaz_hp01_am_train16_v2 (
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
        .SAXIHP0ACLK(1'b0),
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

    reg        tr_start = 1'b0, tr_train_en = 1'b1;
    reg [3:0]  tr_label = 4'd0;
    reg        x8_we = 1'b0;
    reg [6:0]  x8_addr = 7'd0;
    reg [63:0] x8_data = 64'd0;
    reg        w1_we = 1'b0;
    reg [3:0]  w1_lane = 4'd0;
    reg [10:0] w1_idx = 11'd0;
    reg [15:0] w1_data = 16'd0;
    reg        w2_we = 1'b0;
    reg [8:0]  w2_idx = 9'd0;
    reg [15:0] w2_data = 16'd0;

    wire       tr_done;
    wire [3:0] tr_pred;

    ebaz_train16_v2_core u_core (
        .clk(fclk0_buf), .rst(~aresetn),
        .start(tr_start), .train_en(tr_train_en), .label(tr_label),
        .x8_we(x8_we), .x8_waddr(x8_addr), .x8_wdata(x8_data),
        .w1_init_we(w1_we), .w1_init_lane(w1_lane), .w1_init_addr(w1_idx), .w1_init_data(w1_data),
        .w2_init_we(w2_we), .w2_init_addr(w2_idx), .w2_init_data(w2_data),
        .done(tr_done), .pred(tr_pred)
    );

    reg [31:0] x_base = 32'd0, n_samples = 32'd0;
    reg [31:0] beats_left = 32'd0, samples_done = 32'd0, correct_cnt = 32'd0, cyc = 32'd0;
    reg        busy = 1'b0, done = 1'b0, err = 1'b0;
    reg [3:0]  ar_inf = 4'd0;
    reg [6:0]  dm_beat = 7'd0;   // 0..98 (98 data beats + 1 label beat)
    reg        core_busy = 1'b0, smp_ready = 1'b0;

    // Accept DMA beats only when not holding an unconsumed sample in x_mems
    assign hp1_rready = busy && !smp_ready && !core_busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;

    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;
    reg        aw_seen = 1'b0, w_seen = 1'b0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            tr_start<=0; x8_we<=0; w1_we<=0; w2_we<=0;
            busy<=0; done<=0; err<=0; core_busy<=0; smp_ready<=0;
            beats_left<=0; samples_done<=0; correct_cnt<=0; cyc<=0; ar_inf<=0; dm_beat<=0;
            w1_lane<=0; w1_idx<=0; w2_idx<=0;
        end else begin
            tr_start <= 1'b0;
            x8_we <= 1'b0;
            w1_we <= 1'b0;
            w2_we <= 1'b0;
            if (w1_we) w1_idx <= w1_idx + 11'd1;
            if (w2_we) w2_idx <= w2_idx + 9'd1;

            if (busy) begin
                cyc <= cyc + 32'd1;
                case ({ar_fire, rx1 && hp1_rlast})
                    2'b10: ar_inf <= ar_inf + 4'd1;
                    2'b01: if (ar_inf > 4'd0) ar_inf <= ar_inf - 4'd1;
                    default: ;
                endcase
                if (ar_fire) begin
                    hp1_araddr <= hp1_araddr + ((hp1_arlen + 32'd1) << 3);
                    hp1_arid   <= (hp1_arid + 6'd1) & 6'd3;
                    beats_left <= beats_left - (hp1_arlen + 32'd1);
                    if (beats_left <= (hp1_arlen + 32'd1) || (ar_inf + ((rx1 && hp1_rlast) ? 4'd0 : 4'd1)) >= 4'd4)
                        hp1_arvalid <= 1'b0;
                end else if (!hp1_arvalid && beats_left > 32'd0 && ar_inf < 4'd4) begin
                    hp1_arlen   <= (beats_left > 32'd16) ? 4'd15 : (beats_left[3:0] - 4'd1);
                    hp1_arvalid <= 1'b1;
                end

                // DMA beat capture: beats 0..97 -> x8_mem[0..97], beat 98 -> tr_label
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

                // Kick core as soon as sample is ready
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

            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: x_base    <= wdata_r;
                    8'h08: n_samples <= wdata_r;
                    8'h0C: if (wdata_r[0]) begin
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
                        ar_inf       <= 4'd0;
                        hp1_araddr   <= x_base;
                        hp1_arid     <= 6'd0;
                        beats_left   <= (n_samples << 6) + (n_samples << 5) + (n_samples << 1) + n_samples; // n_samples * 99
                        hp1_arlen    <= 4'd15;
                        hp1_arvalid  <= (n_samples != 32'd0);
                    end
                    8'h20: begin w1_idx <= wdata_r[10:0]; w1_lane <= wdata_r[19:16]; end
                    8'h24: begin w1_we <= 1'b1; w1_data <= wdata_r[15:0]; end
                    8'h28: w2_idx <= wdata_r[8:0];
                    8'h2C: begin w2_we <= 1'b1; w2_data <= wdata_r[15:0]; end
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00D1;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= correct_cnt;
                    8'h1C: gp0_rdata <= samples_done;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
