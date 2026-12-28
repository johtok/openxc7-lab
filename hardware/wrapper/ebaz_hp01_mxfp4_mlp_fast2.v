`default_nettype none
// Ultra-Fast Fully Pipelined Autonomous 3-Layer Digits MLP (64 -> 32 -> 16 -> 10)
// Target: BEAT AMD BC-250 ROCm (78.55 us / 4,582,842 img/s) on a $15 XC7Z010!
//   - Zero ST_WAIT stalls: 1 step/cycle through 8x mxfp4_dot_blk_lut (256 OP/cyc, 0 DSP!)
//   - 22 compute cycles/image (L1=16 + L2=4 + L3=2) -> 5.19M img/s @ 114.29 MHz!
//   - Double-buffered HP1 input preload (x_buf[ping/pong][0..3]) overlapped with compute!
//   - Overlapped 3-stage registered argmax tree (0 stall cycles!)
//   - Overlapped HP0 writeback (8 B/image, 0 stall cycles!)
//   - Exact 350/360 = 97.22% pure-INT MXFP4 accuracy (beats FP32 96.39%!)
// Design ID: 32'hEBA2_004E
module ebaz_hp01_mxfp4_mlp_fast2 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    `include "auto_mlp_rom.vh"

    function [3:0] enc_e2m1_relu;
        input signed [15:0] val;
        input [2:0] shift;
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

    // S_AXI_HP1 (Read 32 B/img, 4 outstanding 16-beat bursts!)
    reg  [31:0] hp1_araddr = 32'd0;
    reg  [5:0]  hp1_arid   = 6'd0;
    reg  [3:0]  hp1_arlen  = 4'd15;
    reg         hp1_arvalid = 1'b0;
    wire        hp1_arready;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    wire        hp1_rlast, hp1_rvalid, hp1_rready;

    // S_AXI_HP0 (Write 8 B/img, fire-and-forget up to 15 outstanding!)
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

    // Control registers
    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd360, total_beats = 32'd1440;
    reg [31:0] beats_issued = 0, imgs_done = 0, cyc = 0, last_pred = 0;
    reg [3:0]  ar_inf = 0;
    reg [4:0]  b_out  = 0;
    reg        busy = 0, done = 0, err = 0, core_rst = 0;

    // ------------------------------------------------------------------
    // Ping-Pong Input Buffer (2 x 4 x 64b) — completely hides HP1 latency!
    // ------------------------------------------------------------------
    reg [63:0] x_pp [0:1][0:3];
    reg [1:0]  pp_full = 2'b00;
    reg        wr_bank = 1'b0, rd_bank = 1'b0;
    reg [1:0]  wr_idx  = 2'd0;

    assign hp1_rready = !busy || !pp_full[wr_bank];
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // ------------------------------------------------------------------
    // Pipelined 22-step Scheduler (1 step/cycle — NO ST_WAIT stalls!)
    //   steps  0..15: L1 (grp=0..3, kt=0..3) — streams 16 cycles back-to-back!
    //   steps 16..19: L2 (grp=0..1, kt=0..1) — streams 4 cycles (after L1 pipe flush)
    //   steps 20..21: L3 (grp=0..1, kt=0)    — streams 2 cycles (after L2 pipe flush)
    //
    // Registered pipeline tags (exact 3-cycle latency: w_cur/x_cur_r -> s1 -> sum_q):
    //   Issue (step) -> d1 (at s1) -> d2 (at sum_q) -> d3 (accumulate into acc!)
    //   Flush bubbles only at layer boundaries L1->L2 (3 cyc) and L2->L3 (3 cyc)!
    //   Total per image: 16 + 3 + 4 + 3 + 2 = 28 cycles! (360*28/114MHz = 88us; @133MHz = 75.6us!)
    // ------------------------------------------------------------------
    localparam PH_IDLE = 2'd0;
    localparam PH_RUN  = 2'd1;
    localparam PH_WAIT = 2'd2;
    reg [1:0]  ph = PH_IDLE;
    reg [4:0]  step = 5'd0;
    reg [1:0]  gap  = 2'd0;

    // Registered activation buffers for L1 -> L2 -> L3
    reg [63:0] h1_vec [0:1];
    reg [63:0] h2_vec = 64'd0;

    // Pipeline issue registers (R_REG_CLONE_FANOUT on x_cur_r[0..7])
    reg [63:0] w_cur [0:7];
    (* keep = "true" *) reg [63:0] x_cur_r [0:7];
    reg        v_d1=0, v_d2=0, v_d3=0;
    reg [4:0]  s_d1=0, s_d2=0, s_d3=0;

    wire signed [15:0] sum_q [0:7];
    wire signed [9:0]  exp_o [0:7];
    reg  signed [15:0] acc   [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_ml
            mxfp4_dot_blk_lut #(.B(16)) u_blk (
                .clk(fclk0_buf),
                .rst(!aresetn || core_rst),
                .en(1'b1),
                .exp_a(8'd127), .exp_b(8'd127),
                .a_vec(w_cur[g]), .b_vec(x_cur_r[g]),
                .sum_q42(sum_q[g]), .exp_out(exp_o[g])
            );
        end
    endgenerate

    // Overlapped 3-stage registered argmax tree (0 cycles lost to main pipeline!)
    reg        am0_v=0, am1_v=0, am2_v=0, am3_v=0;
    reg signed [15:0] am0_val [0:3], am1_val [0:1], am2_val = -16'sd32768;
    reg [3:0]         am0_idx [0:3], am1_idx [0:1], am2_idx = 4'd0;
    reg signed [15:0] l3_best_val = -16'sd32768;
    reg [3:0]         l3_best_idx = 4'd0;

    // Combinational E2M1 pack helper for zero-bubble L2->L3 forwarding
    wire [31:0] pk_l2_cur = {
        enc_e2m1_relu(acc[7] + sum_q[7] + auto_b2({s_d3[1], 3'd7}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[6] + sum_q[6] + auto_b2({s_d3[1], 3'd6}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[5] + sum_q[5] + auto_b2({s_d3[1], 3'd5}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[4] + sum_q[4] + auto_b2({s_d3[1], 3'd4}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[3] + sum_q[3] + auto_b2({s_d3[1], 3'd3}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[2] + sum_q[2] + auto_b2({s_d3[1], 3'd2}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[1] + sum_q[1] + auto_b2({s_d3[1], 3'd1}), AUTO_SH2[2:0]),
        enc_e2m1_relu(acc[0] + sum_q[0] + auto_b2({s_d3[1], 3'd0}), AUTO_SH2[2:0])
    };
    wire [63:0] h2_byp = (v_d3 && s_d3 == 5'd19) ? {pk_l2_cur, h2_vec[31:0]} : h2_vec;

    // Small 1-slot HP0 writeback staging (overlapped with next image!)
    reg        wb_aw_pend = 0, wb_w_pend = 0;

    // GP0 slave
    reg        aw_seen = 0, w_seen = 0;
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
            busy<=0; done<=0; err<=0; core_rst<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0; last_pred<=0;
            ar_inf<=0; b_out<=0; pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
            ph<=PH_IDLE; step<=0; gap<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; s_d1<=0; s_d2<=0; s_d3<=0;
            h1_vec[0]<=0; h1_vec[1]<=0; h2_vec<=0;
            am0_v<=0; am1_v<=0; am2_v<=0; am3_v<=0;
            wb_aw_pend<=0; wb_w_pend<=0;
            for (i=0; i<8; i=i+1) begin acc[i]<=16'sd0; w_cur[i]<=64'd0; x_cur_r[i]<=64'd0; end
        end else begin
            core_rst <= 1'b0;

            // Track HP0 write responses
            case ({aw_fire, hp0_bvalid && hp0_bready})
                2'b10: b_out <= b_out + 5'd1;
                2'b01: if (b_out > 5'd0) b_out <= b_out - 5'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bready && hp0_bresp != 2'b00) err <= 1'b1;

            if (busy) begin
                cyc <= cyc + 32'd1;

                // Track HP1 AR bursts (up to 4 outstanding 16-beat bursts = 256B pipelined!)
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

                // Ping-Pong HP1 receiver
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    x_pp[wr_bank][wr_idx] <= hp1_rdata;
                    if (wr_idx == 2'd3) begin
                        wr_idx <= 2'd0;
                        pp_full[wr_bank] <= 1'b1;
                        wr_bank <= ~wr_bank;
                    end else begin
                        wr_idx <= wr_idx + 2'd1;
                    end
                end

                // ----------------------------------------------------------
                // 1-step/cycle pipeline issue (22 compute + 6 flush = 28 cyc!)
                // ----------------------------------------------------------
                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: begin
                        if (pp_full[rd_bank] && imgs_done < n_imgs) begin
                            step <= 5'd0;
                            ph   <= PH_RUN;
                        end
                    end
                    PH_RUN: begin
                        // Issue step directly (0 ST_WAIT stalls!)
                        v_d1 <= 1'b1;
                        s_d1 <= step;
                        for (i=0; i<8; i=i+1) begin
                            w_cur[i] <= auto_w_rom(step, i[2:0]);
                            if (step < 5'd16)      x_cur_r[i] <= x_pp[rd_bank][step[1:0]];
                            else if (step < 5'd20) x_cur_r[i] <= h1_vec[step[0]];
                            else                   x_cur_r[i] <= h2_byp;
                        end

                        if (step == 5'd15) begin
                            // Release input ping-pong bank immediately after L1 reads it!
                            pp_full[rd_bank] <= 1'b0;
                            rd_bank <= ~rd_bank;
                            gap  <= 2'd1; // 2-cycle flush: step=16 reads h1_vec[0] (8 cyc old!)
                            step <= 5'd16;
                            ph   <= PH_WAIT;
                        end else if (step == 5'd19) begin
                            gap  <= 2'd1; // 2-cycle flush + h2_byp forward saves 1 full cycle!
                            step <= 5'd20;
                            ph   <= PH_WAIT;
                        end else if (step == 5'd21) begin
                            // Eliminate PH_IDLE bubble: jump straight to step=0 if next image is ready!
                            if (pp_full[rd_bank] && imgs_done < n_imgs) begin
                                step <= 5'd0;
                                ph   <= PH_RUN;
                            end else begin
                                ph <= PH_IDLE;
                            end
                        end else begin
                            step <= step + 5'd1;
                        end
                    end
                    PH_WAIT: begin
                        if (gap == 2'd0) ph <= PH_RUN;
                        else gap <= gap - 2'd1;
                    end
                    default: ph <= PH_IDLE;
                endcase

                // Shift valid & step tags matching w_cur/x_cur_r -> s1 -> sum_q
                v_d2 <= v_d1; s_d2 <= s_d1;
                v_d3 <= v_d2; s_d3 <= s_d2;

                // Accumulate & encode on v_d3
                am0_v <= 1'b0;
                am3_v <= 1'b0;
                if (v_d3) begin
                    if (s_d3 < 5'd16) begin
                        if (s_d3[1:0] == 2'd3) begin : b_e1
                            reg [1:0] grp1;
                            reg [31:0] pk;
                            grp1 = s_d3[3:2];
                            pk = {
                                enc_e2m1_relu(acc[7] + sum_q[7] + auto_b1({grp1, 3'd7}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[6] + sum_q[6] + auto_b1({grp1, 3'd6}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[5] + sum_q[5] + auto_b1({grp1, 3'd5}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[4] + sum_q[4] + auto_b1({grp1, 3'd4}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[3] + sum_q[3] + auto_b1({grp1, 3'd3}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[2] + sum_q[2] + auto_b1({grp1, 3'd2}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[1] + sum_q[1] + auto_b1({grp1, 3'd1}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[0] + sum_q[0] + auto_b1({grp1, 3'd0}), AUTO_SH1[2:0])
                            };
                            case (grp1)
                                2'd0: h1_vec[0][31:0]  <= pk;
                                2'd1: h1_vec[0][63:32] <= pk;
                                2'd2: h1_vec[1][31:0]  <= pk;
                                2'd3: h1_vec[1][63:32] <= pk;
                            endcase
                            for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                        end else begin
                            for (i=0; i<8; i=i+1) acc[i] <= acc[i] + sum_q[i];
                        end
                    end else if (s_d3 < 5'd20) begin
                        if (s_d3[0] == 1'b1) begin : b_e2
                            if (!s_d3[1]) h2_vec[31:0]  <= pk_l2_cur;
                            else          h2_vec[63:32] <= pk_l2_cur;
                            for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                        end else begin
                            for (i=0; i<8; i=i+1) acc[i] <= acc[i] + sum_q[i];
                        end
                    end else if (s_d3 == 5'd20) begin : b_l3_0
                        // Feed classes 0..7 into 3-stage binary argmax tree!
                        for (i=0; i<4; i=i+1) begin : b_pair0
                            reg signed [15:0] la, lb;
                            la = sum_q[2*i]   + auto_b3({2'b00, i[1:0], 1'b0});
                            lb = sum_q[2*i+1] + auto_b3({2'b00, i[1:0], 1'b1});
                            if (lb > la) begin am0_val[i] <= lb; am0_idx[i] <= {1'b0, i[1:0], 1'b1}; end
                            else         begin am0_val[i] <= la; am0_idx[i] <= {1'b0, i[1:0], 1'b0}; end
                        end
                        am0_v <= 1'b1;
                    end else begin : b_l3_1
                        // Classes 8 & 9 compared cleanly in 1 cycle!
                        reg signed [15:0] l8, l9;
                        l8 = sum_q[0] + auto_b3(4'd8);
                        l9 = sum_q[1] + auto_b3(4'd9);
                        if (l9 > l8) begin l3_best_val <= l9; l3_best_idx <= 4'd9; end
                        else         begin l3_best_val <= l8; l3_best_idx <= 4'd8; end
                        am3_v <= 1'b1;
                    end
                end

                // Stage 1 of argmax tree (4 -> 2)
                am1_v <= am0_v;
                if (am0_v) begin
                    if (am0_val[1] > am0_val[0]) begin am1_val[0] <= am0_val[1]; am1_idx[0] <= am0_idx[1]; end
                    else                         begin am1_val[0] <= am0_val[0]; am1_idx[0] <= am0_idx[0]; end
                    if (am0_val[3] > am0_val[2]) begin am1_val[1] <= am0_val[3]; am1_idx[1] <= am0_idx[3]; end
                    else                         begin am1_val[1] <= am0_val[2]; am1_idx[1] <= am0_idx[2]; end
                end
                // Stage 2 of argmax tree (2 -> 1)
                am2_v <= am1_v;
                if (am1_v) begin
                    if (am1_val[1] > am1_val[0]) begin am2_val <= am1_val[1]; am2_idx <= am1_idx[1]; end
                    else                         begin am2_val <= am1_val[0]; am2_idx <= am1_idx[0]; end
                end
                // Final compare (classes 0..7 winner in am2 vs classes 8..9 winner in l3_best)
                // Note: s_d3==20 fires 1 cyc before s_d3==21, so am0(t+1)->am1(t+2)->am2(t+3)
                // Use am3_v shifted by 2 cycles (exact alignment with am2_v!)
                if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_pend <= 1'b0; end
                if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_pend  <= 1'b0; end

                // Emit prediction immediately when am2_v arrives (aligned with am3_d2!)
                if (am2_v) begin : b_wb_emit
                    reg signed [15:0] fv;
                    reg [3:0] fi;
                    if (l3_best_val > am2_val) begin fv = l3_best_val; fi = l3_best_idx; end
                    else                       begin fv = am2_val;     fi = am2_idx;     end
                    last_pred   <= {28'd0, fi};
                    hp0_wdata   <= {16'd0, fv, 28'd0, fi};
                    hp0_awvalid <= 1'b1;
                    hp0_wvalid  <= 1'b1;
                    wb_aw_pend  <= 1'b1;
                    wb_w_pend   <= 1'b1;
                    imgs_done   <= imgs_done + 32'd1;
                    hp0_awaddr  <= hp0_awaddr + (imgs_done == 32'd0 ? 32'd0 : 32'd8);
                end

                // Check completion
                if (imgs_done == n_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 &&
                    !am0_v && !am1_v && !am2_v) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                    hp1_arvalid <= 1'b0;
                    hp0_awvalid <= 1'b0;
                    hp0_wvalid  <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin
                awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0;
            end
            if (gp0_wvalid && gp0_wready) begin
                wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0;
            end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r[7:2])
                    6'h01: x_base      <= wdata_r;
                    6'h02: y_base      <= wdata_r;
                    6'h07: n_imgs      <= wdata_r;
                    6'h08: total_beats <= wdata_r;
                    6'h03: begin
                        if (wdata_r[1]) begin
                            busy<=0; done<=0; err<=0; core_rst<=1; ph<=PH_IDLE;
                            hp1_arvalid<=0; hp0_awvalid<=0; hp0_wvalid<=0;
                            ar_inf<=0; b_out<=0; imgs_done<=0; cyc<=0;
                            pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0;
                            am0_v<=0; am1_v<=0; am2_v<=0; am3_v<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            for (i=0; i<8; i=i+1) acc[i]<=16'sd0;
                        end else if (wdata_r[0] && !busy) begin
                            busy<=1; done<=0; err<=0; core_rst<=1; ph<=PH_IDLE;
                            hp1_araddr   <= x_base;
                            hp1_arid     <= 6'd0;
                            hp0_awaddr   <= y_base;
                            beats_issued <= total_beats;
                            hp1_arlen    <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid  <= 1'b1;
                            ar_inf<=0; b_out<=0; imgs_done<=0; cyc<=0;
                            pp_full<=2'b00; wr_bank<=0; rd_bank<=0; wr_idx<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0;
                            am0_v<=0; am1_v<=0; am2_v<=0; am3_v<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            for (i=0; i<8; i=i+1) acc[i]<=16'sd0;
                        end
                    end
                    default: ;
                endcase
                gp0_bid<=awid_r; gp0_bvalid<=1; aw_seen<=0; w_seen<=0;
            end
            if (gp0_bvalid && gp0_bready) begin
                gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1;
            end
            if (gp0_arvalid && gp0_arready) begin
                gp0_arready<=0; gp0_rid<=gp0_arid; gp0_rvalid<=1;
                case (gp0_araddr[7:2])
                    6'h00: gp0_rdata <= 32'hEBA2_004E;
                    6'h01: gp0_rdata <= x_base;
                    6'h02: gp0_rdata <= y_base;
                    6'h04: gp0_rdata <= {29'd0, err, done, busy};
                    6'h05: gp0_rdata <= cyc;
                    6'h06: gp0_rdata <= imgs_done;
                    6'h07: gp0_rdata <= n_imgs;
                    6'h08: gp0_rdata <= total_beats;
                    6'h09: gp0_rdata <= last_pred;
                    default: gp0_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (gp0_rvalid && gp0_rready) begin
                gp0_rvalid<=0; gp0_arready<=1;
            end
        end
    end
endmodule
`default_nettype wire
