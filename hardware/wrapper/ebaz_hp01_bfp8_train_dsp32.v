`default_nettype none
// Autonomous On-FPGA BFP8/Q8.8 Training & Inference Engine (64 -> 32 -> 10)
// Design ID: 32'hEBA2_00C5
//   - Executes FULL training loop ON-CHIP with ZERO host backward/weight math:
//       1. Forward:  z1 = x*W1 + b1, h1 = ReLU(z1)>>9, z2 = h1*W2 + b2
//       2. Loss:     dz2[c] = clamp((z2[c]>>8) - (c==y ? 127 : 0), -127, 127)
//       3. Backward: dh1[j] = W2[j,:]*dz2, dz1[j] = (z1[j]>0) ? clamp(dh1[j]>>6) : 0
//       4. SGD:      W2 -= (h1*dz2)>>3, b2 -= dz2<<2, W1 -= (x*dz1)>>4, b1 -= dz1<<1
//   - 32 parallel W1 lanes + 10 parallel W2 lanes = 42 DSP48E1, 32 RAMB18E1!
//   - ~210 cyc/train sample -> ~2.1 us/sample @ 100 MHz (~476,000 train samples/s!)
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C5
//   0x04 (W): x_base (DMA phys, 72 B/sample = 64 pixel B + y B + 7 pad)
//   0x08 (W): y_base
//   0x0C (W): bit0=start, bit1=train_en (1=train, 0=eval), bit2=init_w (LFSR)
//   0x10 (R): status {29'd0, err, done, busy}
//   0x14 (R): cyc
//   0x18 (R): samples_done
//   0x1C (W): n_samples
//   0x20 (W): total_beats (n_samples * 9)
//   0x24 (R): correct_cnt
module ebaz_hp01_bfp8_train_dsp32 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function signed [15:0] sat_w16;
        input signed [23:0] v;
        begin
            if (v > 24'sd32512)       sat_w16 = 16'sd32512;
            else if (v < -24'sd32512) sat_w16 = -16'sd32512;
            else                      sat_w16 = v[15:0];
        end
    endfunction

    function signed [7:0] sat_i8;
        input signed [23:0] v;
        begin
            if (v > 24'sd127)       sat_i8 = 8'sd127;
            else if (v < -24'sd127) sat_i8 = -8'sd127;
            else                    sat_i8 = v[7:0];
        end
    endfunction

    function signed [19:0] sat_b20;
        input signed [23:0] v;
        begin
            if (v > 24'sd520000)       sat_b20 = 20'sd520000;
            else if (v < -24'sd520000) sat_b20 = -20'sd520000;
            else                       sat_b20 = v[19:0];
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
    // On-chip Q8.8 master weights: W1 (32 lanes x 64x16b = 32 RAMB18E1), W2 (10 lanes x 32x16b)
    // -------------------------------------------------------------------------
    localparam PH_IDLE=3'd0, PH_INIT=3'd1, PH_FWD1=3'd2, PH_FWD2=3'd3,
               PH_LOSS=3'd4, PH_BWD2=3'd5, PH_UPD1=3'd6, PH_EVAL=3'd7;
    reg [2:0] ph=PH_IDLE;
    reg       wait1=0;
    reg [5:0] idx=0;       // 0..63 for INIT/FWD1/UPD1, 0..31 for FWD2/BWD2
    reg [31:0] lfsr=32'hACE1_1234;

    reg        w1_we=0, w2_we=0;
    reg [5:0]  w1_waddr=0;
    reg [4:0]  w2_waddr=0;
    wire [5:0] w1_raddr = idx;
    wire [4:0] w2_raddr = idx[4:0];
    reg signed [15:0] w1_rd [0:31];
    reg signed [15:0] w1_wd [0:31];
    reg signed [15:0] w2_rd [0:9];
    reg signed [15:0] w2_wd [0:9];

    genvar gj, gc;
    generate
        for (gj = 0; gj < 32; gj = gj + 1) begin : g_w1
            (* ram_style = "block" *) reg signed [15:0] mem [0:63];
            always @(posedge fclk0_buf) begin
                if (w1_we) mem[w1_waddr] <= w1_wd[gj];
                w1_rd[gj] <= mem[w1_raddr];
            end
        end
        for (gc = 0; gc < 10; gc = gc + 1) begin : g_w2
            (* ram_style = "distributed" *) reg signed [15:0] mem [0:31];
            always @(posedge fclk0_buf) begin
                if (w2_we) mem[w2_waddr] <= w2_wd[gc];
                w2_rd[gc] <= mem[w2_raddr];
            end
        end
    endgenerate

    // Biases (Q8.8 scaled x16 = 20b signed, high 12b used as bias)
    reg signed [19:0] b1 [0:31];
    reg signed [19:0] b2 [0:9];

    // Sample buffer (64 pixel bytes + 1 label byte)
    reg [7:0] x_buf [0:63];
    reg [3:0] y_lbl=0;
    reg [3:0] dm_beat=0;
    reg       smp_ready=0;

    // Layer activations & gradients
    reg signed [23:0] z1 [0:31];
    reg        [7:0]  h1 [0:31];
    reg signed [7:0]  dz1 [0:31];
    reg [3:0]         am_best_i=0;
    reg signed [23:0] am_best_v=0;
    reg signed [23:0] z2 [0:9];
    reg signed [7:0]  dz2 [0:9];
    reg signed [15:0] bwd_p [0:9];
    reg               bwd_pv=0;
    reg [4:0]         bwd_pi=0;
    reg               bwd_pos=0;

    // Config & status
    reg [31:0] x_base=0, y_base=0, n_samples=0, total_beats=0;
    reg        busy=0, done=0, err=0, train_en=0;
    reg [31:0] beats_issued=0, samples_done=0, correct_cnt=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // 1-cycle aligned read regs for W1/W2 pipeline
    reg        v_d1=0;
    reg [2:0]  p_d1=0;
    reg [5:0]  i_d1=0;
    reg [7:0]  x_d1=0, h_d1=0;
    reg        wb_pend=0;

    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    assign hp1_rready = !smp_ready && busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // Shared multiplier bank: 32 (W1 fwd+sgd) + 10 (W2 fwd+sgd) + 10 (W2 bwd) = 52 DSP48E1!
    // Keeps xc7z010clg400-1 (80 DSP48E1) well below limit!
    reg signed [8:0]  m1_a;
    reg signed [7:0]  m1_b [0:31];
    reg signed [16:0] m1_p [0:31];
    reg signed [8:0]  m2_a;
    reg signed [7:0]  m2_b [0:9];
    reg signed [16:0] m2_p [0:9];
    integer mi;
    always @(*) begin
        m1_a = $signed({1'b0, x_d1});
        for (mi = 0; mi < 32; mi = mi + 1) begin
            m1_b[mi] = (p_d1 == PH_FWD1) ? $signed(w1_rd[mi][15:8]) : dz1[mi];
            m1_p[mi] = m1_a * m1_b[mi];
        end
        m2_a = $signed({1'b0, h_d1});
        for (mi = 0; mi < 10; mi = mi + 1) begin
            m2_b[mi] = (p_d1 == PH_FWD2) ? $signed(w2_rd[mi][15:8]) : dz2[mi];
            m2_p[mi] = m2_a * m2_b[mi];
        end
    end

    integer i;
    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; train_en<=0;
            beats_issued<=0; samples_done<=0; correct_cnt<=0; cyc<=0;
            ar_inf<=0; b_out<=0; dm_beat<=0; smp_ready<=0; wb_pend<=0;
            ph<=PH_IDLE; wait1<=0; idx<=0; w1_we<=0; w2_we<=0; v_d1<=0; bwd_pv<=0; lfsr<=32'hACE1_1234;
            for (i=0; i<32; i=i+1) begin b1[i]<=0; z1[i]<=0; h1[i]<=0; dz1[i]<=0; end
            for (i=0; i<10; i=i+1) begin b2[i]<=0; z2[i]<=0; dz2[i]<=0; end
        end else begin
            w1_we <= 1'b0;
            w2_we <= 1'b0;
            v_d1  <= 1'b0;
            bwd_pv <= 1'b0;
            case ({aw_fire, hp0_bvalid})
                2'b10: b_out <= b_out + 5'd1;
                2'b01: if (b_out > 5'd0) b_out <= b_out - 5'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bresp != 2'b00) err <= 1'b1;
            if (aw_fire) hp0_awvalid <= 1'b0;
            if (w_fire)  hp0_wvalid  <= 1'b0;
            if (!hp0_awvalid && !hp0_wvalid) wb_pend <= 1'b0;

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

                // DMA load: 8 beats of pixels (64 B) + 1 beat label (y_lbl) = 9 beats/sample
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    if (dm_beat < 4'd8) begin
                        x_buf[{dm_beat[2:0], 3'd0}] <= hp1_rdata[7:0];
                        x_buf[{dm_beat[2:0], 3'd1}] <= hp1_rdata[15:8];
                        x_buf[{dm_beat[2:0], 3'd2}] <= hp1_rdata[23:16];
                        x_buf[{dm_beat[2:0], 3'd3}] <= hp1_rdata[31:24];
                        x_buf[{dm_beat[2:0], 3'd4}] <= hp1_rdata[39:32];
                        x_buf[{dm_beat[2:0], 3'd5}] <= hp1_rdata[47:40];
                        x_buf[{dm_beat[2:0], 3'd6}] <= hp1_rdata[55:48];
                        x_buf[{dm_beat[2:0], 3'd7}] <= hp1_rdata[63:56];
                        dm_beat <= dm_beat + 4'd1;
                    end else begin
                        y_lbl     <= hp1_rdata[3:0];
                        dm_beat   <= 4'd0;
                        smp_ready <= 1'b1;
                    end
                end

                // Compute / Train FSM
                case (ph)
                    PH_IDLE: begin
                        if (smp_ready && samples_done < n_samples) begin
                            for (i=0; i<32; i=i+1) z1[i] <= $signed({{4{b1[i][19]}}, b1[i]}) >>> 8;
                            for (i=0; i<10; i=i+1) z2[i] <= $signed({{4{b2[i][19]}}, b2[i]}) >>> 8;
                            idx <= 6'd0; ph <= PH_FWD1;
                        end
                    end
                    PH_FWD1: begin
                        v_d1 <= 1'b1; p_d1 <= PH_FWD1; i_d1 <= idx; x_d1 <= x_buf[idx];
                        if (idx == 6'd63) begin idx <= 6'd0; wait1 <= 1'b1; ph <= PH_FWD2; end
                        else idx <= idx + 6'd1;
                    end
                    PH_FWD2: begin
                        if (wait1) wait1 <= 1'b0;
                        else begin
                            v_d1 <= 1'b1; p_d1 <= PH_FWD2; i_d1 <= idx; h_d1 <= h1[idx[4:0]];
                            if (idx == 6'd31) begin idx <= 6'd0; ph <= PH_LOSS; end
                            else idx <= idx + 6'd1;
                        end
                    end
                    PH_LOSS: begin
                        // Serial 10-cycle argmax (eliminates 24 MHz critical path!)
                        if (!v_d1) begin
                            if (idx == 6'd0) begin
                                am_best_v <= z2[0];
                                am_best_i <= 4'd0;
                                dz2[0] <= sat_i8((z2[0] >>> 8) - ((y_lbl == 4'd0) ? 24'sd127 : 24'sd0));
                                idx <= 6'd1;
                            end else if (idx < 6'd10) begin
                                if (z2[idx[3:0]] > am_best_v) begin
                                    am_best_v <= z2[idx[3:0]];
                                    am_best_i <= idx[3:0];
                                end
                                dz2[idx[3:0]] <= sat_i8((z2[idx[3:0]] >>> 8) - ((y_lbl == idx[3:0]) ? 24'sd127 : 24'sd0));
                                idx <= idx + 6'd1;
                            end else begin
                                if (am_best_i == y_lbl) correct_cnt <= correct_cnt + 32'd1;
                                samples_done <= samples_done + 32'd1;
                                idx <= 6'd0;
                                if (train_en) ph <= PH_BWD2;
                                else begin smp_ready <= 1'b0; ph <= PH_IDLE; end
                            end
                        end
                    end
                    PH_BWD2: begin
                        v_d1 <= 1'b1; p_d1 <= PH_BWD2; i_d1 <= idx; h_d1 <= h1[idx[4:0]];
                        if (idx == 6'd31) begin
                            for (i=0; i<10; i=i+1) b2[i] <= sat_b20($signed({{4{b2[i][19]}}, b2[i]}) - $signed({{16{dz2[i][7]}}, dz2[i]} <<< 2));
                            idx <= 6'd0; wait1 <= 1'b1; ph <= PH_UPD1;
                        end else idx <= idx + 6'd1;
                    end
                    PH_UPD1: begin
                        if (wait1 || bwd_pv) wait1 <= 1'b0;
                        else begin
                            v_d1 <= 1'b1; p_d1 <= PH_UPD1; i_d1 <= idx; x_d1 <= x_buf[idx];
                            if (idx == 6'd63) begin
                                for (i=0; i<32; i=i+1) b1[i] <= sat_b20($signed({{4{b1[i][19]}}, b1[i]}) - $signed({{16{dz1[i][7]}}, dz1[i]} <<< 1));
                                smp_ready <= 1'b0;
                                idx <= 6'd0; ph <= PH_IDLE;
                            end else idx <= idx + 6'd1;
                        end
                    end
                    default: ph <= PH_IDLE;
                endcase

                // Registered datapath execution aligned to v_d1
                if (v_d1) begin
                    case (p_d1)
                        PH_FWD1: begin
                            for (i=0; i<32; i=i+1) begin
                                z1[i] <= z1[i] + {{7{m1_p[i][16]}}, m1_p[i]};
                            end
                            if (i_d1 == 6'd63) begin
                                for (i=0; i<32; i=i+1) begin : b_relu
                                    reg signed [23:0] nv;
                                    nv = z1[i] + {{7{m1_p[i][16]}}, m1_p[i]};
                                    z1[i] <= nv;
                                    if (nv <= 24'sd0) h1[i] <= 8'd0;
                                    else if ((nv >>> 9) > 24'sd127) h1[i] <= 8'd127;
                                    else h1[i] <= nv[16:9];
                                end
                            end
                        end
                        PH_FWD2: begin
                            for (i=0; i<10; i=i+1) begin
                                z2[i] <= z2[i] + {{7{m2_p[i][16]}}, m2_p[i]};
                            end
                        end
                        PH_BWD2: begin
                            for (i=0; i<10; i=i+1) begin
                                bwd_p[i] <= $signed(w2_rd[i][15:8]) * $signed(dz2[i]);
                                w2_wd[i] <= sat_w16($signed({{8{w2_rd[i][15]}}, w2_rd[i]}) - ($signed({{7{m2_p[i][16]}}, m2_p[i]}) >>> 3));
                            end
                            w2_we <= 1'b1; w2_waddr <= i_d1[4:0];
                            bwd_pv <= 1'b1; bwd_pi <= i_d1[4:0]; bwd_pos <= (z1[i_d1[4:0]] > 24'sd0);
                        end
                        PH_UPD1: begin
                            for (i=0; i<32; i=i+1) begin
                                w1_wd[i] <= sat_w16($signed({{8{w1_rd[i][15]}}, w1_rd[i]}) - ($signed({{7{m1_p[i][16]}}, m1_p[i]}) >>> 4));
                            end
                            w1_we <= 1'b1; w1_waddr <= i_d1;
                        end
                        default: ;
                    endcase
                end

                // Stage 2 of BWD2: sum registered bwd_p[0..9] -> dz1
                if (bwd_pv) begin : b_bwd_sum
                    reg signed [23:0] s0, s1, s2, s3, s4, dh;
                    s0 = {{8{bwd_p[0][15]}}, bwd_p[0]} + {{8{bwd_p[1][15]}}, bwd_p[1]};
                    s1 = {{8{bwd_p[2][15]}}, bwd_p[2]} + {{8{bwd_p[3][15]}}, bwd_p[3]};
                    s2 = {{8{bwd_p[4][15]}}, bwd_p[4]} + {{8{bwd_p[5][15]}}, bwd_p[5]};
                    s3 = {{8{bwd_p[6][15]}}, bwd_p[6]} + {{8{bwd_p[7][15]}}, bwd_p[7]};
                    s4 = {{8{bwd_p[8][15]}}, bwd_p[8]} + {{8{bwd_p[9][15]}}, bwd_p[9]};
                    dh = (s0 + s1) + (s2 + s3) + s4;
                    dz1[bwd_pi] <= bwd_pos ? sat_i8(dh >>> 6) : 8'sd0;
                end

                if (samples_done >= n_samples && !v_d1 && !bwd_pv && !wb_pend && b_out == 5'd0 && ph == PH_IDLE) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0;
                end
            end else if (ph == PH_INIT) begin
                // On-chip LFSR weight initialization (~[-32, +31] in Q8.8)
                lfsr <= {lfsr[30:0], lfsr[31] ^ lfsr[21] ^ lfsr[1] ^ lfsr[0]};
                for (i=0; i<32; i=i+1) begin
                    w1_wd[i] <= {{2{lfsr[(i)%24 + 5]}}, lfsr[(i)%24 +: 6], 8'd0};
                end
                w1_we <= 1'b1; w1_waddr <= idx;
                if (idx < 6'd32) begin
                    for (i=0; i<10; i=i+1) w2_wd[i] <= {{2{lfsr[(i+7)%24 + 5]}}, lfsr[(i+7)%24 +: 6], 8'd0};
                    w2_we <= 1'b1; w2_waddr <= idx[4:0];
                end
                if (idx == 6'd63) begin
                    for (i=0; i<32; i=i+1) b1[i] <= 20'sd0;
                    for (i=0; i<10; i=i+1) b2[i] <= 20'sd0;
                    idx <= 6'd0; ph <= PH_IDLE; done <= 1'b1;
                end else idx <= idx + 6'd1;
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: x_base      <= wdata_r;
                    8'h08: y_base      <= wdata_r;
                    8'h1C: n_samples   <= wdata_r;
                    8'h20: total_beats <= wdata_r;
                    8'h0C: begin
                        if (wdata_r[2]) begin
                            busy <= 1'b0; done <= 1'b0; err <= 1'b0; idx <= 6'd0; ph <= PH_INIT;
                        end else if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; err <= 1'b0; train_en <= wdata_r[1];
                            hp1_araddr <= x_base; hp1_arid <= 6'd0;
                            hp1_arlen  <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            samples_done <= 32'd0; correct_cnt <= 32'd0; cyc <= 32'd0;
                            ar_inf <= 4'd0; b_out <= 5'd0; dm_beat <= 4'd0; smp_ready <= 1'b0;
                            ph <= PH_IDLE; wait1 <= 1'b0; idx <= 6'd0; v_d1 <= 1'b0;
                        end
                    end
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00C5;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= samples_done;
                    8'h1C: gp0_rdata <= n_samples;
                    8'h24: gp0_rdata <= correct_cnt;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
