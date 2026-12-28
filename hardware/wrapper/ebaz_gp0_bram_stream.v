`default_nettype none
// #1: Live M_AXI_GP0 (0x4000_0000) -> BRAM Streaming Harness (RAMB36E1)
// Exact register map matching hardware/fpga_load/gp0_stream_bench.c:
//   0x00  Design ID       (RO: 32'hEBA2_0010)
//   0x04  Interface Ver   (RO: 32'h0001_0000)
//   0x08  Control         (WO: bit0=start, bit1=rst)
//   0x0C  Status          (RO: bit0=busy, bit1=done)
//   0x10  Cycle Count Lo  (RO)
//   0x14  Cycle Count Hi  (RO)
//   0x18  Input BRAM Data (WO: auto-increments write pointer)
//   0x1C  Output Checksum (RO: XOR/rotate signature of processed stream)
module ebaz_gp0_bram_stream (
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

    // AXI3 GP0 wires
    wire        gp0_aresetn;
    wire [11:0] gp0_awid, gp0_arid;
    reg  [11:0] gp0_bid = 12'd0, gp0_rid = 12'd0;
    wire [31:0] gp0_awaddr, gp0_araddr, gp0_wdata;
    reg  [31:0] gp0_rdata = 32'd0;
    wire [3:0]  gp0_wstrb;
    wire        gp0_awvalid, gp0_wvalid, gp0_bready, gp0_arvalid, gp0_rready;
    reg         gp0_awready = 1'b1, gp0_wready = 1'b1, gp0_bvalid = 1'b0;
    reg         gp0_arready = 1'b1, gp0_rvalid = 1'b0;

    wire        aresetn = gp0_aresetn & fclk_resetn[0];

    assign eth_txd = gem_txd[3:0];
    assign gpio_in[3:2]   = 2'b00;
    assign gpio_in[4]     = fclk_resetn[0];
    assign gpio_in[5]     = gp0_aresetn;
    assign gpio_in[27:6]  = 22'd0;
    assign gpio_in[30:28] = 3'b101;
    assign gpio_in[31]    = 1'b1;
    assign gpio_in[63:32] = 32'd0;

    BUFG fclk0_bufg (.I(fclk[0]), .O(fclk0_buf));
    IOBUF mdio_buf (.IO(eth_mdio), .I(mdio_out), .O(mdio_in), .T(~mdio_tn));
    genvar n;
    for (n = 0; n < 2; n = n + 1) begin : led_io
        IOBUF led_buf (.IO(led[n]), .I(gpio_out[n]), .O(gpio_in[n]), .T(~gpio_tn[n]));
    end

    PS7 ps (
        .FCLKCLK(fclk),
        .FCLKRESETN(fclk_resetn),
        .MAXIGP0ACLK(fclk0_buf),
        .MAXIGP0ARESETN(gp0_aresetn),
        .MAXIGP0AWID(gp0_awid),
        .MAXIGP0AWADDR(gp0_awaddr),
        .MAXIGP0AWVALID(gp0_awvalid),
        .MAXIGP0AWREADY(gp0_awready),
        .MAXIGP0WDATA(gp0_wdata),
        .MAXIGP0WSTRB(gp0_wstrb),
        .MAXIGP0WVALID(gp0_wvalid),
        .MAXIGP0WREADY(gp0_wready),
        .MAXIGP0BID(gp0_bid),
        .MAXIGP0BRESP(2'b00),
        .MAXIGP0BVALID(gp0_bvalid),
        .MAXIGP0BREADY(gp0_bready),
        .MAXIGP0ARID(gp0_arid),
        .MAXIGP0ARADDR(gp0_araddr),
        .MAXIGP0ARVALID(gp0_arvalid),
        .MAXIGP0ARREADY(gp0_arready),
        .MAXIGP0RID(gp0_rid),
        .MAXIGP0RDATA(gp0_rdata),
        .MAXIGP0RRESP(2'b00),
        .MAXIGP0RLAST(1'b1),
        .MAXIGP0RVALID(gp0_rvalid),
        .MAXIGP0RREADY(gp0_rready),
        .EMIOUART0RX(uart_rx),
        .EMIOUART0TX(uart_tx),
        .EMIOUART0CTSN(1'b0),
        .EMIOUART0DSRN(1'b1),
        .EMIOUART0DCDN(1'b1),
        .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in),
        .EMIOGPIOO(gpio_out),
        .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk),
        .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),
        .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd),
        .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0),
        .EMIOENET0GMIICOL(1'b0),
        .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOENET0MDIOI(mdio_in),
        .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn)
    );

    // BRAM streaming engine registers (matching bram_stream_harness.v)
    localparam integer DEPTH  = 256;
    localparam integer ADDR_W = 8;
    reg [31:0]       mem [0:DEPTH-1];
    reg [ADDR_W-1:0] wr_ptr = 8'd0;
    reg [ADDR_W-1:0] rd_ptr = 8'd0;
    reg [31:0]       mem_q  = 32'd0;
    reg [63:0]       cyc    = 64'd0;
    reg [31:0]       csum   = 32'd0;
    reg              busy   = 1'b0;
    reg              done   = 1'b0;

    reg        aw_seen = 1'b0, w_seen = 1'b0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;

    always @(posedge fclk0_buf) begin
        mem_q <= mem[rd_ptr];
        if (!aresetn) begin
            gp0_awready <= 1'b1; gp0_wready <= 1'b1; gp0_bvalid <= 1'b0; gp0_bid <= 12'd0;
            gp0_arready <= 1'b1; gp0_rvalid <= 1'b0; gp0_rid <= 12'd0; gp0_rdata <= 32'd0;
            aw_seen <= 1'b0; w_seen <= 1'b0;
            wr_ptr <= 8'd0; rd_ptr <= 8'd0; cyc <= 64'd0; csum <= 32'd0;
            busy <= 1'b0; done <= 1'b0;
        end else begin
            // Write channel
            if (gp0_awvalid && gp0_awready) begin
                awid_r <= gp0_awid; awaddr_r <= gp0_awaddr[7:0];
                aw_seen <= 1'b1; gp0_awready <= 1'b0;
            end
            if (gp0_wvalid && gp0_wready) begin
                wdata_r <= gp0_wdata; w_seen <= 1'b1; gp0_wready <= 1'b0;
            end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r[7:2])
                    6'h02: begin // 0x08 Control
                        if (wdata_r[1]) begin
                            wr_ptr <= 8'd0; rd_ptr <= 8'd0;
                            cyc <= 64'd0; csum <= 32'd0;
                            busy <= 1'b0; done <= 1'b0;
                        end else if (wdata_r[0] && !busy) begin
                            busy <= 1'b1; done <= 1'b0;
                            rd_ptr <= 8'd0; cyc <= 64'd0; csum <= 32'd0;
                        end
                    end
                    6'h06: begin // 0x18 BRAM input write
                        mem[wr_ptr] <= wdata_r;
                        wr_ptr <= wr_ptr + 8'd1;
                    end
                    default: ;
                endcase
                gp0_bid <= awid_r; gp0_bvalid <= 1'b1;
                aw_seen <= 1'b0; w_seen <= 1'b0;
            end
            if (gp0_bvalid && gp0_bready) begin
                gp0_bvalid <= 1'b0; gp0_awready <= 1'b1; gp0_wready <= 1'b1;
            end

            // Streaming engine (1 word/cycle out of synchronous BRAM)
            if (busy) begin
                cyc <= cyc + 64'd1;
                csum <= {csum[30:0], csum[31]} ^ mem_q;
                if (rd_ptr == DEPTH - 1) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                end else begin
                    rd_ptr <= rd_ptr + 8'd1;
                end
            end

            // Read channel
            if (gp0_arvalid && gp0_arready) begin
                gp0_arready <= 1'b0;
                gp0_rid <= gp0_arid;
                gp0_rvalid <= 1'b1;
                case (gp0_araddr[7:2])
                    6'h00: gp0_rdata <= 32'hEBA2_0010;
                    6'h01: gp0_rdata <= 32'h0001_0000;
                    6'h03: gp0_rdata <= {30'd0, done, busy};
                    6'h04: gp0_rdata <= cyc[31:0];
                    6'h05: gp0_rdata <= cyc[63:32];
                    6'h07: gp0_rdata <= csum;
                    default: gp0_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (gp0_rvalid && gp0_rready) begin
                gp0_rvalid <= 1'b0;
                gp0_arready <= 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
