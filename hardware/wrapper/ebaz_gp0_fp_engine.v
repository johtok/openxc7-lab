`default_nettype none
// Live M_AXI_GP0 (0x4000_0000) -> Exact MXFP4 (E8M0 + 16x E2M1) Dot-Product Engine!
// Reuses our exhaustively verified (256/256) fp4_e2m1_mul.v + mxfp4_dot_blk.v!
// Register map:
//   0x00  Design ID       (RO: 32'hEBA2_0030)
//   0x04  Exponents       (RW: [7:0]=exp_a, [15:8]=exp_b)
//   0x08  a_vec[31:0]     (RW: 8 x E2M1)
//   0x0C  a_vec[63:32]    (RW: 8 x E2M1)
//   0x10  b_vec[31:0]     (RW: 8 x E2M1)
//   0x14  b_vec[63:32]    (RW: 8 x E2M1)
//   0x18  Control         (WO: bit0=start, bit1=rst)
//   0x1C  Status          (RO: bit0=done)
//   0x20  sum_q42         (RO: sign-extended 32-bit exact Q4.2 dot product)
//   0x24  exp_out         (RO: sign-extended 32-bit shared exponent)
//   0x28  Cycle Counter   (RO: hardware latency in FCLK0 cycles)
module ebaz_gp0_fp_engine (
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
    reg  [31:0] gp0_rdata = 32'd0;
    wire [3:0]  gp0_wstrb;
    wire        gp0_awvalid, gp0_wvalid, gp0_bready, gp0_arvalid, gp0_rready;
    reg         gp0_awready = 1'b1, gp0_wready = 1'b1, gp0_bvalid = 1'b0;
    reg         gp0_arready = 1'b1, gp0_rvalid = 1'b0;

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
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );

    reg [7:0]  exp_a = 8'd127, exp_b = 8'd127;
    reg [63:0] a_vec = 64'd0, b_vec = 64'd0;
    reg [2:0]  pipe_cnt = 3'd0;
    reg        busy = 1'b0, done = 1'b0;
    reg [31:0] cyc = 32'd0;

    wire signed [15:0] sum_q42;
    wire signed [9:0]  exp_out;
    mxfp4_dot_blk #(.B(16)) u_mx (
        .clk(fclk0_buf),
        .rst(~aresetn),
        .en(busy),
        .exp_a(exp_a),
        .exp_b(exp_b),
        .a_vec(a_vec),
        .b_vec(b_vec),
        .sum_q42(sum_q42),
        .exp_out(exp_out)
    );

    reg        aw_seen = 1'b0, w_seen = 1'b0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready <= 1'b1; gp0_wready <= 1'b1; gp0_bvalid <= 1'b0; gp0_bid <= 12'd0;
            gp0_arready <= 1'b1; gp0_rvalid <= 1'b0; gp0_rid <= 12'd0; gp0_rdata <= 32'd0;
            aw_seen <= 1'b0; w_seen <= 1'b0;
            exp_a <= 8'd127; exp_b <= 8'd127; a_vec <= 64'd0; b_vec <= 64'd0;
            pipe_cnt <= 3'd0; busy <= 1'b0; done <= 1'b0; cyc <= 32'd0;
        end else begin
            if (busy) begin
                cyc <= cyc + 32'd1;
                if (pipe_cnt == 3'd2) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                end else begin
                    pipe_cnt <= pipe_cnt + 3'd1;
                end
            end

            if (gp0_awvalid && gp0_awready) begin
                awid_r <= gp0_awid; awaddr_r <= gp0_awaddr[7:0];
                aw_seen <= 1'b1; gp0_awready <= 1'b0;
            end
            if (gp0_wvalid && gp0_wready) begin
                wdata_r <= gp0_wdata; w_seen <= 1'b1; gp0_wready <= 1'b0;
            end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r[7:2])
                    6'h01: begin exp_a <= wdata_r[7:0]; exp_b <= wdata_r[15:8]; end
                    6'h02: a_vec[31:0]  <= wdata_r;
                    6'h03: a_vec[63:32] <= wdata_r;
                    6'h04: b_vec[31:0]  <= wdata_r;
                    6'h05: b_vec[63:32] <= wdata_r;
                    6'h06: begin
                        if (wdata_r[1]) begin
                            busy <= 1'b0; done <= 1'b0; pipe_cnt <= 3'd0; cyc <= 32'd0;
                        end else if (wdata_r[0]) begin
                            busy <= 1'b1; done <= 1'b0; pipe_cnt <= 3'd0; cyc <= 32'd0;
                        end
                    end
                    default: ;
                endcase
                gp0_bid <= awid_r; gp0_bvalid <= 1'b1;
                aw_seen <= 1'b0; w_seen <= 1'b0;
            end
            if (gp0_bvalid && gp0_bready) begin
                gp0_bvalid <= 1'b0; gp0_awready <= 1'b1; gp0_wready <= 1'b1;
            end

            if (gp0_arvalid && gp0_arready) begin
                gp0_arready <= 1'b0; gp0_rid <= gp0_arid; gp0_rvalid <= 1'b1;
                case (gp0_araddr[7:2])
                    6'h00: gp0_rdata <= 32'hEBA2_0030;
                    6'h01: gp0_rdata <= {16'd0, exp_b, exp_a};
                    6'h07: gp0_rdata <= {31'd0, done};
                    6'h08: gp0_rdata <= {{16{sum_q42[15]}}, sum_q42};
                    6'h09: gp0_rdata <= {{22{exp_out[9]}}, exp_out};
                    6'h0A: gp0_rdata <= cyc;
                    default: gp0_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (gp0_rvalid && gp0_rready) begin
                gp0_rvalid <= 1'b0; gp0_arready <= 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
