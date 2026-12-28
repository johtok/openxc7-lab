`default_nettype none
// Fully Autonomous On-Chip 3-Layer Digits MLP (64 -> 32 -> 16 -> 10)
// Pure-INTEGER MXFP4 (E2M1, ZERO float, ZERO DSP48E1, 97.22% test accuracy!)
// Runs ALL 3 layers + ReLU + E2M1 requant + argmax(0..9) autonomously on FPGA!
//   - S_AXI_HP1 (Read):  streams 32 B (4 x 64b beats) per 8x8 digit image
//   - S_AXI_HP0 (Write): writes 8 B {16'd0, max_logit, 28'd0, pred[3:0]} per image
// Design ID: 32'hEBA2_004B
module ebaz_hp01_mxfp4_mlp_auto (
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

    // Exact 7-threshold unsigned E2M1 encoder after ReLU + fixed right-shift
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

    // S_AXI_HP1 (Read 32 B/image)
    reg  [31:0] hp1_araddr = 32'd0;
    reg  [3:0]  hp1_arlen  = 4'd0;
    reg         hp1_arvalid = 1'b0;
    wire        hp1_arready;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    wire        hp1_rlast, hp1_rvalid, hp1_rready;

    // S_AXI_HP0 (Write 8 B/image)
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
        .SAXIHP1ARID(6'd0), .SAXIHP1ARADDR(hp1_araddr),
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

    // Autonomous FSM states
    localparam ST_IDLE   = 3'd0;
    localparam ST_LOAD_X = 3'd1;
    localparam ST_STEP   = 3'd2;
    localparam ST_WAIT   = 3'd3;
    localparam ST_EMIT   = 3'd4;
    localparam ST_WB     = 3'd5;
    localparam ST_DONE   = 3'd6;
    localparam ST_ARGMAX = 3'd7;

    reg [2:0]  st = ST_IDLE;
    reg [31:0] x_base = 32'd0, y_base = 32'd0, n_imgs = 32'd360, total_beats = 32'd1440;
    reg [31:0] beats_issued = 0, imgs_done = 0, cyc = 0, last_pred = 0;
    reg        busy = 0, done = 0, err = 0, core_rst = 0;
    reg        ar_inflight = 0, wb_aw_done = 0, wb_w_done = 0;
    reg [3:0]  b_outstanding = 4'd0;

    // On-chip image & activation registers
    reg [63:0] x_img [0:3];
    reg [1:0]  x_cnt = 2'd0;
    reg [63:0] h1_vec [0:1];
    reg [63:0] h2_vec = 64'd0;
    reg [4:0]  step = 5'd0;
    reg [1:0]  wait_cnt = 2'd0;
    reg [2:0]  am_idx = 3'd0;

    reg signed [15:0] acc [0:7];
    reg signed [15:0] best_val = -16'sd32768;
    reg [3:0]         best_idx = 4'd0;

    // R_REG_CLONE_FANOUT: 8x local kept x_cur_r[0..7] broadcast registers
    reg [63:0] w_cur [0:7];
    (* keep = "true" *) reg [63:0] x_cur_r [0:7];
    reg        mx_en = 1'b0;
    wire signed [15:0] sum_q [0:7];
    wire signed [9:0]  exp_o [0:7];

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_ml
            mxfp4_dot_blk_lut #(.B(16)) u_blk (
                .clk(fclk0_buf),
                .rst(!aresetn || core_rst),
                .en(mx_en),
                .exp_a(8'd127), .exp_b(8'd127),
                .a_vec(w_cur[g]), .b_vec(x_cur_r[g]),
                .sum_q42(sum_q[g]), .exp_out(exp_o[g])
            );
        end
    endgenerate

    assign hp1_rready = !busy || (st == ST_LOAD_X);
    wire rx1 = busy && hp1_rvalid && hp1_rready;
    wire ar_fire = busy && hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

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
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arlen<=0;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            st<=ST_IDLE; busy<=0; done<=0; err<=0; core_rst<=0;
            ar_inflight<=0; wb_aw_done<=0; wb_w_done<=0; b_outstanding<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0; last_pred<=0;
            x_cnt<=0; step<=0; wait_cnt<=0; am_idx<=0; mx_en<=0; h2_vec<=0;
            best_val<=-16'sd32768; best_idx<=0;
            h1_vec[0]<=0; h1_vec[1]<=0;
            for (i=0; i<4; i=i+1) x_img[i]<=64'd0;
            for (i=0; i<8; i=i+1) begin acc[i]<=16'sd0; w_cur[i]<=64'd0; x_cur_r[i]<=64'd0; end
        end else begin
            core_rst <= 1'b0;
            mx_en    <= 1'b0;

            case ({aw_fire, hp0_bvalid && hp0_bready})
                2'b10: b_outstanding <= b_outstanding + 4'd1;
                2'b01: if (b_outstanding > 4'd0) b_outstanding <= b_outstanding - 4'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bready && hp0_bresp != 2'b00) err <= 1'b1;

            if (busy) begin
                cyc <= cyc + 32'd1;

                // Keep HP1 AR bursts fed continuously (16 beats = 4 images per burst)
                if (ar_fire) begin
                    hp1_arvalid  <= 1'b0;
                    ar_inflight  <= 1'b1;
                    hp1_araddr   <= hp1_araddr + ((hp1_arlen + 32'd1) << 3);
                    beats_issued <= beats_issued - (hp1_arlen + 32'd1);
                end else if (!hp1_arvalid && !ar_inflight && beats_issued > 32'd0) begin
                    hp1_arlen    <= (beats_issued > 32'd16) ? 4'd15 : (beats_issued[3:0] - 4'd1);
                    hp1_arvalid  <= 1'b1;
                end
                if (rx1 && hp1_rlast) ar_inflight <= 1'b0;

                case (st)
                    ST_LOAD_X: begin
                        if (rx1) begin
                            if (hp1_rresp != 2'b00) err <= 1'b1;
                            x_img[x_cnt] <= hp1_rdata;
                            if (x_cnt == 2'd3) begin
                                x_cnt <= 2'd0;
                                step  <= 5'd0;
                                for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                                best_val <= -16'sd32768;
                                best_idx <= 4'd0;
                                st <= ST_STEP;
                            end else x_cnt <= x_cnt + 2'd1;
                        end
                    end

                    ST_STEP: begin
                        // Select weight row from ROM + cloned activation vector
                        for (i=0; i<8; i=i+1) begin
                            w_cur[i] <= auto_w_rom(step, i[2:0]);
                            if (step < 5'd16)      x_cur_r[i] <= x_img[step[1:0]];
                            else if (step < 5'd20) x_cur_r[i] <= h1_vec[step[0]];
                            else                   x_cur_r[i] <= h2_vec;
                        end
                        mx_en    <= 1'b1;
                        wait_cnt <= 2'd0;
                        st       <= ST_WAIT;
                    end

                    ST_WAIT: begin
                        // Flush 2-cycle mxfp4_dot_blk_lut pipeline cleanly
                        mx_en <= 1'b1;
                        if (wait_cnt == 2'd2) begin
                            for (i=0; i<8; i=i+1) acc[i] <= acc[i] + sum_q[i];
                            // End of neuron group?
                            if ((step < 5'd16 && step[1:0] == 2'd3) ||
                                (step >= 5'd16 && step < 5'd20 && step[0] == 1'b1) ||
                                (step >= 5'd20)) begin
                                st <= ST_EMIT;
                            end else begin
                                step <= step + 5'd1;
                                st   <= ST_STEP;
                            end
                        end else wait_cnt <= wait_cnt + 2'd1;
                    end

                    ST_EMIT: begin
                        if (step < 5'd16) begin : b_l1
                            reg [1:0] grp1;
                            reg [31:0] pk;
                            grp1 = step[3:2];
                            pk = {
                                enc_e2m1_relu(acc[7] + auto_b1({grp1, 3'd7}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[6] + auto_b1({grp1, 3'd6}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[5] + auto_b1({grp1, 3'd5}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[4] + auto_b1({grp1, 3'd4}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[3] + auto_b1({grp1, 3'd3}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[2] + auto_b1({grp1, 3'd2}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[1] + auto_b1({grp1, 3'd1}), AUTO_SH1[2:0]),
                                enc_e2m1_relu(acc[0] + auto_b1({grp1, 3'd0}), AUTO_SH1[2:0])
                            };
                            case (grp1)
                                2'd0: h1_vec[0][31:0]  <= pk;
                                2'd1: h1_vec[0][63:32] <= pk;
                                2'd2: h1_vec[1][31:0]  <= pk;
                                2'd3: h1_vec[1][63:32] <= pk;
                            endcase
                        end else if (step < 5'd20) begin : b_l2
                            reg grp2;
                            reg [31:0] pk;
                            grp2 = step[1];
                            pk = {
                                enc_e2m1_relu(acc[7] + auto_b2({grp2, 3'd7}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[6] + auto_b2({grp2, 3'd6}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[5] + auto_b2({grp2, 3'd5}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[4] + auto_b2({grp2, 3'd4}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[3] + auto_b2({grp2, 3'd3}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[2] + auto_b2({grp2, 3'd2}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[1] + auto_b2({grp2, 3'd1}), AUTO_SH2[2:0]),
                                enc_e2m1_relu(acc[0] + auto_b2({grp2, 3'd0}), AUTO_SH2[2:0])
                            };
                            if (!grp2) h2_vec[31:0]  <= pk;
                            else       h2_vec[63:32] <= pk;
                        end else if (step == 5'd20) begin
                            // Pipelined 1-element/cycle argmax (breaks 8x serial comparator chain!)
                            am_idx <= 3'd0;
                            st     <= ST_ARGMAX;
                        end else begin
                            am_idx <= 3'd0;
                            st     <= ST_ARGMAX;
                        end

                        if (step < 5'd20) begin
                            for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                            step <= step + 5'd1;
                            st   <= ST_STEP;
                        end
                    end

                    ST_ARGMAX: begin : b_am
                        reg signed [15:0] lv;
                        lv = acc[am_idx] + auto_b3({step == 5'd21, am_idx});
                        if (lv > best_val) begin
                            best_val <= lv;
                            best_idx <= {step == 5'd21, am_idx};
                        end
                        if (step == 5'd20 && am_idx == 3'd7) begin
                            for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                            step <= 5'd21;
                            st   <= ST_STEP;
                        end else if (step == 5'd21 && am_idx == 3'd1) begin
                            last_pred   <= (lv > best_val) ? 32'd9 : {28'd0, best_idx};
                            hp0_wdata   <= {16'd0, (lv > best_val) ? lv : best_val, 28'd0, (lv > best_val) ? 4'd9 : best_idx};
                            hp0_awvalid <= 1'b1;
                            hp0_wvalid  <= 1'b1;
                            wb_aw_done  <= 1'b0;
                            wb_w_done   <= 1'b0;
                            for (i=0; i<8; i=i+1) acc[i] <= 16'sd0;
                            st <= ST_WB;
                        end else begin
                            am_idx <= am_idx + 3'd1;
                        end
                    end

                    ST_WB: begin
                        if (aw_fire) begin hp0_awvalid <= 1'b0; wb_aw_done <= 1'b1; end
                        if (w_fire)  begin hp0_wvalid  <= 1'b0; wb_w_done  <= 1'b1; end
                        if ((wb_aw_done || aw_fire) && (wb_w_done || w_fire)) begin
                            hp0_awaddr <= hp0_awaddr + 32'd8;
                            imgs_done  <= imgs_done + 32'd1;
                            if (imgs_done + 32'd1 >= n_imgs) st <= ST_DONE;
                            else st <= ST_LOAD_X;
                        end
                    end

                    ST_DONE: begin
                        if (b_outstanding == 4'd0) begin
                            busy <= 1'b0; done <= 1'b1;
                            hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                            st <= ST_IDLE;
                        end
                    end
                    default: st <= ST_IDLE;
                endcase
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
                            busy<=0; done<=0; err<=0; core_rst<=1; st<=ST_IDLE;
                            hp1_arvalid<=0; hp0_awvalid<=0; hp0_wvalid<=0;
                            ar_inflight<=0; b_outstanding<=0; imgs_done<=0; cyc<=0; x_cnt<=0;
                        end else if (wdata_r[0] && !busy) begin
                            busy<=1; done<=0; err<=0; core_rst<=1; st<=ST_LOAD_X;
                            hp1_araddr   <= x_base;
                            hp0_awaddr   <= y_base;
                            beats_issued <= total_beats;
                            hp1_arlen    <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid  <= 1'b1;
                            ar_inflight  <= 1'b0;
                            b_outstanding<= 4'd0;
                            imgs_done    <= 32'd0;
                            cyc          <= 32'd0;
                            x_cnt        <= 2'd0;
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
                    6'h00: gp0_rdata <= 32'hEBA2_004B;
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
