`default_nettype none
// 6-lane Q5.27 (32-bit signed) GL2 Implicit Chord Solver for PortHamiltonianLoudspeakerV4 (0xEBA2_00DA)
// GP0 Register Map:
//   0x00 (R): ID = 32'hEBA2_00DA
//   0x04 (W): {29'd0, cmd[1:0], start}   (0=chord_update, 1=gl2_step, 2=init_k)
//   0x08 (R): {30'd0, done, busy}
//   0x0C (R): cyc
//   0x10 (W): h_half (Q5.27)
//   0x14 (W): {13'd0, m_lane[2:0], 8'd0, m_addr[7:0]}   0x18 (W): m_data (auto-inc m_addr)
//   0x1C (W): r_addr (0..35)                            0x20 (W): r_data (auto-inc r_addr)
//   0x24 (W): z_addr (0..17)                            0x28 (W): z_wdata (auto-inc z_addr)
//   0x2C (R): z_rdata (indexed by z_addr)               0x30 (W): k_raddr (0..35)  0x34 (R): k_rdata
module ebaz_hp01_ph_gl2 (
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
    reg [1:0]  c_cmd = 2'd0;
    reg [31:0] h_half = 32'd0;
    reg        m_we = 1'b0;
    reg [2:0]  m_lane = 3'd0;
    reg [7:0]  m_addr = 8'd0;
    reg [31:0] m_data = 32'd0;
    reg        r_we = 1'b0;
    reg [5:0]  r_addr = 6'd0;
    reg [31:0] r_data = 32'd0;
    reg        z_we = 1'b0;
    reg [4:0]  z_addr = 5'd0;
    reg [31:0] z_wdata = 32'd0;
    reg [5:0]  k_raddr = 6'd0;
    wire [31:0] z_rdata, k_rdata;
    wire       c_done;

    ebaz_ph_gl2_core u_core (
        .clk(fclk0_buf), .rst(~aresetn),
        .start(c_start), .cmd(c_cmd), .h_half(h_half),
        .m_we(m_we), .m_lane(m_lane), .m_addr(m_addr), .m_data(m_data),
        .r_we(r_we), .r_addr(r_addr), .r_data(r_data),
        .z_we(z_we), .z_addr(z_addr), .z_wdata(z_wdata), .z_raddr(z_addr), .z_rdata(z_rdata),
        .k_raddr(k_raddr), .k_rdata(k_rdata),
        .done(c_done)
    );

    reg        busy = 1'b0, done = 1'b0;
    reg [31:0] cyc = 32'd0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;
    reg        aw_seen = 1'b0, w_seen = 1'b0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            c_start<=0; m_we<=0; r_we<=0; z_we<=0;
            busy<=0; done<=0; cyc<=0;
            m_lane<=0; m_addr<=0; r_addr<=0; z_addr<=0; k_raddr<=0;
        end else begin
            c_start <= 1'b0; m_we <= 1'b0; r_we <= 1'b0; z_we <= 1'b0;
            if (m_we) m_addr <= m_addr + 8'd1;
            if (r_we) r_addr <= r_addr + 6'd1;
            if (z_we) z_addr <= z_addr + 5'd1;

            if (busy) begin
                cyc <= cyc + 32'd1;
                if (c_done) begin busy <= 1'b0; done <= 1'b1; end
            end

            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: if (wdata_r[0]) begin c_cmd <= wdata_r[2:1]; c_start <= 1'b1; busy <= 1'b1; done <= 1'b0; cyc <= 32'd0; end
                    8'h10: h_half  <= wdata_r;
                    8'h14: begin m_addr <= wdata_r[7:0]; m_lane <= wdata_r[18:16]; end
                    8'h18: begin m_we <= 1'b1; m_data <= wdata_r; end
                    8'h1C: r_addr  <= wdata_r[5:0];
                    8'h20: begin r_we <= 1'b1; r_data <= wdata_r; end
                    8'h24: z_addr  <= wdata_r[4:0];
                    8'h28: begin z_we <= 1'b1; z_wdata <= wdata_r; end
                    8'h30: k_raddr <= wdata_r[5:0];
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00DA;
                    8'h08: gp0_rdata <= {30'd0, done, busy};
                    8'h0C: gp0_rdata <= cyc;
                    8'h2C: gp0_rdata <= z_rdata;
                    8'h34: gp0_rdata <= k_rdata;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
