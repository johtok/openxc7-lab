`default_nettype none
// Little's Law Pipelined S_AXI_HP0 (64-bit DDR3) Read-Burst DMA for EBAZ4205!
// Issues up to 4 OUTSTANDING 16-beat (128B) AR requests concurrently (ARID 0..3)
// to hide the 31-cycle DDR3 round-trip latency measured on ebaz_hp0_dma_bench!
// Same GP0 register map (0xEBA2_0041) -> reuses hp0_dma_bench directly!
module ebaz_hp0_dma_pipe (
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

    // S_AXI_HP0 (up to 4 outstanding 16-beat x 8B = 128B INCR bursts!)
    reg  [31:0] hp0_araddr  = 32'd0;
    reg  [5:0]  hp0_arid    = 6'd0;
    reg         hp0_arvalid = 1'b0;
    wire        hp0_arready;
    wire [63:0] hp0_rdata;
    wire [1:0]  hp0_rresp;
    wire        hp0_rlast, hp0_rvalid;
    wire        hp0_rready = 1'b1;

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
        // S_AXI_HP0 pipelined 64-bit read master
        .SAXIHP0ACLK(fclk0_buf),
        .SAXIHP0ARID(hp0_arid),
        .SAXIHP0ARADDR(hp0_araddr),
        .SAXIHP0ARLEN(4'd15),
        .SAXIHP0ARSIZE(3'b011),
        .SAXIHP0ARBURST(2'b01),
        .SAXIHP0ARLOCK(2'b00),
        .SAXIHP0ARCACHE(4'b0011),
        .SAXIHP0ARPROT(3'b000),
        .SAXIHP0ARQOS(4'b0000),
        .SAXIHP0ARVALID(hp0_arvalid),
        .SAXIHP0ARREADY(hp0_arready),
        .SAXIHP0RDATA(hp0_rdata),
        .SAXIHP0RRESP(hp0_rresp),
        .SAXIHP0RLAST(hp0_rlast),
        .SAXIHP0RVALID(hp0_rvalid),
        .SAXIHP0RREADY(hp0_rready),
        .SAXIHP0AWVALID(1'b0),
        .SAXIHP0WVALID(1'b0),
        .SAXIHP0BREADY(1'b0),
        .SAXIHP0RDISSUECAP1EN(1'b1), // enable deeper read issue capability!
        .SAXIHP0WRISSUECAP1EN(1'b0),
        // EMIO
        .EMIOUART0RX(uart_rx), .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1), .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in), .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );

    reg [31:0] base_addr   = 32'd0;
    reg [31:0] num_bursts  = 32'd512;
    reg [31:0] ar_left     = 32'd0;
    reg [31:0] r_left      = 32'd0;
    reg [3:0]  inflight    = 4'd0;
    reg [31:0] beats_read  = 32'd0;
    reg [31:0] cyc         = 32'd0;
    reg [31:0] csum_lo     = 32'd0, csum_hi = 32'd0;
    reg        busy = 1'b0, done = 1'b0, err = 1'b0;

    wire ar_fire = busy && hp0_arvalid && hp0_arready;
    wire r_fire  = busy && hp0_rvalid && hp0_rlast;

    reg        aw_seen = 1'b0, w_seen = 1'b0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready <= 1'b1; gp0_wready <= 1'b1; gp0_bvalid <= 1'b0; gp0_bid <= 12'd0;
            gp0_arready <= 1'b1; gp0_rvalid <= 1'b0; gp0_rid <= 12'd0; gp0_rdata <= 32'd0;
            aw_seen <= 1'b0; w_seen <= 1'b0;
            hp0_arvalid <= 1'b0; hp0_araddr <= 32'd0; hp0_arid <= 6'd0;
            busy <= 1'b0; done <= 1'b0; err <= 1'b0;
            ar_left <= 32'd0; r_left <= 32'd0; inflight <= 4'd0;
            beats_read <= 32'd0; cyc <= 32'd0; csum_lo <= 32'd0; csum_hi <= 32'd0;
        end else begin
            if (busy) begin
                cyc <= cyc + 32'd1;

                // Track inflight count atomically across simultaneous AR & RLAST
                case ({ar_fire, r_fire})
                    2'b10: inflight <= inflight + 4'd1;
                    2'b01: inflight <= inflight - 4'd1;
                    default: ;
                endcase

                // Pipelined AR issuer: keep up to 4 bursts in flight!
                if (ar_fire) begin
                    ar_left    <= ar_left - 32'd1;
                    hp0_araddr <= hp0_araddr + 32'd128;
                    hp0_arid   <= (hp0_arid + 6'd1) & 6'd3;
                    if (ar_left <= 32'd1 || (inflight + (r_fire ? 4'd0 : 4'd1)) >= 4'd4)
                        hp0_arvalid <= 1'b0;
                end else if (!hp0_arvalid && ar_left > 32'd0 && inflight < 4'd4) begin
                    hp0_arvalid <= 1'b1;
                end

                // Always-ready R sink (1 beat/cycle peak = 8 bytes/cycle!)
                if (hp0_rvalid) begin
                    beats_read <= beats_read + 32'd1;
                    csum_lo    <= {csum_lo[30:0], csum_lo[31]} ^ hp0_rdata[31:0];
                    csum_hi    <= csum_hi ^ hp0_rdata[63:32];
                    if (hp0_rresp != 2'b00) err <= 1'b1;
                    if (hp0_rlast) begin
                        if (r_left <= 32'd1) begin
                            busy        <= 1'b0;
                            done        <= 1'b1;
                            hp0_arvalid <= 1'b0;
                        end else begin
                            r_left <= r_left - 32'd1;
                        end
                    end
                end
            end

            // GP0 write channel
            if (gp0_awvalid && gp0_awready) begin
                awid_r <= gp0_awid; awaddr_r <= gp0_awaddr[7:0];
                aw_seen <= 1'b1; gp0_awready <= 1'b0;
            end
            if (gp0_wvalid && gp0_wready) begin
                wdata_r <= gp0_wdata; w_seen <= 1'b1; gp0_wready <= 1'b0;
            end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r[7:2])
                    6'h01: base_addr  <= wdata_r;
                    6'h02: num_bursts <= wdata_r;
                    6'h03: begin
                        if (wdata_r[1]) begin
                            busy <= 1'b0; done <= 1'b0; err <= 1'b0;
                            hp0_arvalid <= 1'b0; cyc <= 32'd0; beats_read <= 32'd0;
                        end else if (wdata_r[0] && !busy) begin
                            busy        <= 1'b1;
                            done        <= 1'b0;
                            err         <= 1'b0;
                            hp0_araddr  <= base_addr;
                            hp0_arid    <= 6'd0;
                            hp0_arvalid <= 1'b1;
                            ar_left     <= num_bursts;
                            r_left      <= num_bursts;
                            inflight    <= 4'd0;
                            beats_read  <= 32'd0;
                            cyc         <= 32'd0;
                            csum_lo     <= 32'd0;
                            csum_hi     <= 32'd0;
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

            // GP0 read channel
            if (gp0_arvalid && gp0_arready) begin
                gp0_arready <= 1'b0; gp0_rid <= gp0_arid; gp0_rvalid <= 1'b1;
                case (gp0_araddr[7:2])
                    6'h00: gp0_rdata <= 32'hEBA2_0041;
                    6'h01: gp0_rdata <= base_addr;
                    6'h02: gp0_rdata <= num_bursts;
                    6'h04: gp0_rdata <= {29'd0, err, done, busy};
                    6'h05: gp0_rdata <= cyc;
                    6'h06: gp0_rdata <= beats_read;
                    6'h07: gp0_rdata <= csum_lo;
                    6'h08: gp0_rdata <= csum_hi;
                    default: gp0_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (gp0_rvalid && gp0_rready) begin
                gp0_rvalid <= 1'b0; gp0_arready <= 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
