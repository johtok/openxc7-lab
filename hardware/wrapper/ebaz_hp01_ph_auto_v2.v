`default_nettype none
// EBAZ4205 PortHamiltonianLoudspeakerV4 Real-Time Autonomous PL Engine v2 (0xEBA2_00E1)
// Same GP0 map as 0xEBA2_00E0, plus 0x84=A11, 0x88=A12, 0x8C=A21, 0x90=A22 (Q5.27 * h * K_DIV)
module ebaz_hp01_ph_auto_v2 (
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
        .SAXIGP0ACLK(1'b0), .SAXIGP1ACLK(1'b0), .SAXIHP0ACLK(1'b0), .SAXIHP1ACLK(1'b0),
        .EMIOUART1RX(uart_rx), .EMIOUART1TX(uart_tx),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),   .EMIOENET0GMIIRXD({4'b0000, eth_rxd}),
        .EMIOENET0GMIIRXER(1'b0),       .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0GMIITXD(gem_txd),     .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0MDIOI(mdio_in),       .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn),      .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn)
    );

    reg        c_start = 1'b0;
    reg [1:0]  run_mode = 2'd0;
    reg [2:0]  core_cmd = 3'd0;
    reg [10:0] n_samples = 11'd1;
    reg [31:0] h_half = 32'd0, a11 = 32'd0, a12 = 32'd0, a21 = 32'd0, a22 = 32'd0;

    reg        m_we = 1'b0; reg [2:0] m_lane = 3'd0; reg [7:0] m_addr = 8'd0; reg [31:0] m_data = 32'd0;
    reg        l1_we = 1'b0; reg [12:0] l1_addr = 13'd0; reg [15:0] l1_data = 16'd0;
    reg        l2_we = 1'b0; reg [13:0] l2_addr = 14'd0; reg [15:0] l2_data = 16'd0;
    reg        sl_we = 1'b0; reg [8:0] sl_addr = 9'd0; reg [15:0] sl_data = 16'd0;
    reg        m0w_we = 1'b0; reg [2:0] m0w_lane = 3'd0; reg [7:0] m0w_addr = 8'd0; reg [15:0] m0w_data = 16'd0;
    reg        m0b_we = 1'b0; reg [6:0] m0b_addr = 7'd0; reg [15:0] m0b_data = 16'd0;
    reg        m1w_we = 1'b0; reg m1w_lane = 1'b0; reg [7:0] m1w_addr = 8'd0; reg [15:0] m1w_data = 16'd0;
    reg        m1b_we = 1'b0; reg [5:0] m1b_addr = 6'd0; reg [15:0] m1b_data = 16'd0;

    reg        uc_we = 1'b0; reg [9:0] uc_addr = 10'd0; reg [31:0] uc_data = 32'd0;
    reg        rg_we = 1'b0; reg [7:0] rg_addr = 8'd0, rg_raddr = 8'd0; reg [31:0] rg_wdata = 32'd0;
    reg        ac_we = 1'b0; reg [1:0] ac_sel = 2'd0; reg [7:0] ac_addr = 8'd0; reg [31:0] ac_data = 32'd0;
    reg        ui_we = 1'b0; reg [11:0] ui_addr = 12'd0; reg [31:0] ui_data = 32'd0;
    reg [11:0] yo_raddr = 12'd0;

    wire [31:0] rg_rdata, yo_rdata;
    wire        c_done;
    wire [10:0] sample_cnt;
    wire [9:0]  pc_out;

    ebaz_ph_auto_v2_core u_core (
        .clk(fclk0_buf), .rst(~aresetn),
        .start(c_start), .n_samples(n_samples), .run_mode(run_mode), .core_cmd(core_cmd),
        .h_half(h_half), .a11(a11), .a12(a12), .a21(a21), .a22(a22),
        .m_we(m_we), .m_lane(m_lane), .m_addr(m_addr), .m_data(m_data),
        .l1_we(l1_we), .l1_addr(l1_addr), .l1_data(l1_data),
        .l2_we(l2_we), .l2_addr(l2_addr), .l2_data(l2_data),
        .sl_we(sl_we), .sl_addr(sl_addr), .sl_data(sl_data),
        .m0w_we(m0w_we), .m0w_lane(m0w_lane), .m0w_addr(m0w_addr), .m0w_data(m0w_data),
        .m0b_we(m0b_we), .m0b_addr(m0b_addr), .m0b_data(m0b_data),
        .m1w_we(m1w_we), .m1w_lane(m1w_lane), .m1w_addr(m1w_addr), .m1w_data(m1w_data),
        .m1b_we(m1b_we), .m1b_addr(m1b_addr), .m1b_data(m1b_data),
        .uc_we(uc_we), .uc_addr(uc_addr), .uc_data(uc_data),
        .rg_we(rg_we), .rg_addr(rg_addr), .rg_wdata(rg_wdata), .rg_raddr(rg_raddr), .rg_rdata(rg_rdata),
        .ac_we(ac_we), .ac_sel(ac_sel), .ac_addr(ac_addr), .ac_data(ac_data),
        .ui_we(ui_we), .ui_addr(ui_addr), .ui_data(ui_data),
        .yo_raddr(yo_raddr), .yo_rdata(yo_rdata),
        .done(c_done), .sample_cnt(sample_cnt), .pc_out(pc_out)
    );

    reg        busy = 1'b0, done = 1'b0;
    reg [31:0] cyc = 32'd0;
    reg [11:0] awid_r = 12'd0; reg [7:0] awaddr_r = 8'd0; reg [31:0] wdata_r = 32'd0;
    reg        aw_seen = 1'b0, w_seen = 1'b0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0; busy<=0; done<=0; cyc<=0;
            c_start<=0; m_we<=0; l1_we<=0; l2_we<=0; sl_we<=0;
            m0w_we<=0; m0b_we<=0; m1w_we<=0; m1b_we<=0;
            uc_we<=0; rg_we<=0; ac_we<=0; ui_we<=0;
        end else begin
            c_start<=0; m_we<=0; l1_we<=0; l2_we<=0; sl_we<=0;
            m0w_we<=0; m0b_we<=0; m1w_we<=0; m1b_we<=0;
            uc_we<=0; rg_we<=0; ac_we<=0; ui_we<=0;
            if (m_we) m_addr <= m_addr + 8'd1;
            if (l1_we) l1_addr <= l1_addr + 13'd1;
            if (l2_we) l2_addr <= l2_addr + 14'd1;
            if (sl_we) sl_addr <= sl_addr + 9'd1;
            if (m0w_we) m0w_addr <= m0w_addr + 8'd1;
            if (m0b_we) m0b_addr <= m0b_addr + 7'd1;
            if (m1w_we) m1w_addr <= m1w_addr + 8'd1;
            if (m1b_we) m1b_addr <= m1b_addr + 6'd1;
            if (uc_we) uc_addr <= uc_addr + 10'd1;
            if (rg_we) rg_addr <= rg_addr + 8'd1;
            if (ac_we) ac_addr <= ac_addr + 8'd1;
            if (ui_we) ui_addr <= ui_addr + 12'd1;

            if (busy) begin
                cyc <= cyc + 32'd1;
                if (c_done) begin busy <= 1'b0; done <= 1'b1; end
            end

            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: if (wdata_r[0]) begin run_mode<=wdata_r[2:1]; core_cmd<=wdata_r[5:3]; c_start<=1; busy<=1; done<=0; cyc<=0; end
                    8'h10: h_half    <= wdata_r;
                    8'h14: n_samples <= wdata_r[10:0];
                    8'h18: begin m_addr<=wdata_r[7:0]; m_lane<=wdata_r[18:16]; end
                    8'h1C: begin m_we<=1; m_data<=wdata_r; end
                    8'h20: l1_addr   <= wdata_r[12:0];
                    8'h24: begin l1_we<=1; l1_data<=wdata_r[15:0]; end
                    8'h28: l2_addr   <= wdata_r[13:0];
                    8'h2C: begin l2_we<=1; l2_data<=wdata_r[15:0]; end
                    8'h30: sl_addr   <= wdata_r[8:0];
                    8'h34: begin sl_we<=1; sl_data<=wdata_r[15:0]; end
                    8'h38: begin m0w_addr<=wdata_r[7:0]; m0w_lane<=wdata_r[18:16]; end
                    8'h3C: begin m0w_we<=1; m0w_data<=wdata_r[15:0]; end
                    8'h40: m0b_addr  <= wdata_r[6:0];
                    8'h44: begin m0b_we<=1; m0b_data<=wdata_r[15:0]; end
                    8'h48: begin m1w_addr<=wdata_r[7:0]; m1w_lane<=wdata_r[16]; end
                    8'h4C: begin m1w_we<=1; m1w_data<=wdata_r[15:0]; end
                    8'h50: m1b_addr  <= wdata_r[5:0];
                    8'h54: begin m1b_we<=1; m1b_data<=wdata_r[15:0]; end
                    8'h58: uc_addr   <= wdata_r[9:0];
                    8'h5C: begin uc_we<=1; uc_data<=wdata_r; end
                    8'h60: begin rg_addr<=wdata_r[7:0]; rg_raddr<=wdata_r[7:0]; end
                    8'h64: begin rg_we<=1; rg_wdata<=wdata_r; end
                    8'h68: begin ac_addr<=wdata_r[7:0]; ac_sel<=wdata_r[17:16]; end
                    8'h6C: begin ac_we<=1; ac_data<=wdata_r; end
                    8'h70: ui_addr   <= wdata_r[11:0];
                    8'h74: begin ui_we<=1; ui_data<=wdata_r; end
                    8'h78: yo_raddr  <= wdata_r[11:0];
                    8'h84: a11       <= wdata_r;
                    8'h88: a12       <= wdata_r;
                    8'h8C: a21       <= wdata_r;
                    8'h90: a22       <= wdata_r;
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00E1;
                    8'h08: gp0_rdata <= {11'd0, sample_cnt, pc_out[9:0] & 10'h3FF};
                    8'h0C: gp0_rdata <= cyc;
                    8'h10: gp0_rdata <= {30'd0, done, busy};
                    8'h7C: gp0_rdata <= yo_rdata;
                    8'h80: gp0_rdata <= rg_rdata;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
