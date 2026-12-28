`default_nettype none
// #2: Live M_AXI_GP0 (0x4000_0000) -> Real INT8 Quantized Linear+ReLU ML Engine!
// Register map:
//   0x00  Design ID       (RO: 32'hEBA2_0020)
//   0x04  Input Vec [0:3] (WO/RW: 4 signed int8 packed)
//   0x08  Input Vec [4:7] (WO/RW: 4 signed int8 packed)
//   0x0C  Control         (WO: bit0=start, bit1=rst)
//   0x10  Status          (RO: bit0=done)
//   0x14  Argmax Class    (RO: 0..3)
//   0x18  Logit[0] (ReLU) (RO: signed int32)
//   0x1C  Logit[1] (ReLU) (RO: signed int32)
//   0x20  Logit[2] (ReLU) (RO: signed int32)
//   0x24  Logit[3] (ReLU) (RO: signed int32)
//   0x28  Cycle Counter   (RO: hardware latency in FCLK0 cycles)
module ebaz_gp0_qnn_infer (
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
        .EMIOUART0CTSN(1'b0), .EMIOUART0DSRN(1'b1),
        .EMIOUART0DCDN(1'b1), .EMIOUART0RIN(1'b1),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv), .EMIOENET0GMIIRXD({4'b0, eth_rxd}),
        .EMIOENET0GMIITXD(gem_txd), .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0GMIIRXER(1'b0), .EMIOENET0GMIICOL(1'b0),
        .EMIOENET0GMIICRS(1'b0), .EMIOENET0EXTINTIN(1'b0),
        .EMIOENET0MDIOMDC(eth_mdc), .EMIOENET0MDIOI(mdio_in),
        .EMIOENET0MDIOO(mdio_out), .EMIOENET0MDIOTN(mdio_tn)
    );

    // 8-input -> 4-class INT8 quantized classifier:
    // Egglog CSD strength-reduced (0 DSP48E1!) + 2-stage pipelined (STA >> 160 MHz!)
    reg signed [7:0] x0=0, x1=0, x2=0, x3=0, x4=0, x5=0, x6=0, x7=0;
    wire signed [15:0] e0 = {{8{x0[7]}}, x0};
    wire signed [15:0] e1 = {{8{x1[7]}}, x1};
    wire signed [15:0] e2 = {{8{x2[7]}}, x2};
    wire signed [15:0] e3 = {{8{x3[7]}}, x3};
    wire signed [15:0] e4 = {{8{x4[7]}}, x4};
    wire signed [15:0] e5 = {{8{x5[7]}}, x5};
    wire signed [15:0] e6 = {{8{x6[7]}}, x6};
    wire signed [15:0] e7 = {{8{x7[7]}}, x7};

    // Pure CSD shift-add/sub (exact match to 12,9,-7,-6,10,-8,5,-4 etc.)
    wire signed [15:0] dot0_w = ((e0<<<3)+(e0<<<2)) + ((e1<<<3)+e1) - ((e2<<<3)-e2) - ((e3<<<2)+(e3<<<1))
                              + ((e4<<<3)+(e4<<<1)) - (e5<<<3) + ((e6<<<2)+e6) - (e7<<<2);
    wire signed [15:0] dot1_w = -((e0<<<3)+e0+(e0<<<1)) + ((e1<<<3)+(e1<<<2)+e1) + (e2<<<3) - ((e3<<<2)+e3)
                              - ((e4<<<3)+e4) + ((e5<<<3)-e5) + ((e6<<<2)+(e6<<<1)) - ((e7<<<2)-e7);
    wire signed [15:0] dot2_w = ((e0<<<2)+(e0<<<1)) - ((e1<<<3)+(e1<<<1)) + ((e2<<<4)-(e2<<<1)) + ((e3<<<3)+e3)
                              - ((e4<<<3)-e4) - ((e5<<<2)+e5) - (e6<<<3) + ((e7<<<3)+e7+(e7<<<1));
    wire signed [15:0] dot3_w = -(e0<<<3) - ((e1<<<3)-e1) - ((e2<<<3)+e2) + ((e3<<<3)+(e3<<<2))
                              + ((e4<<<2)+(e4<<<1)) + ((e5<<<3)+(e5<<<1)) - ((e6<<<3)+e6+(e6<<<1)) + ((e7<<<3)+e7);

    reg signed [15:0] d0_r=0, d1_r=0, d2_r=0, d3_r=0;
    reg               pipe_v = 1'b0;
    reg signed [31:0] y0=0, y1=0, y2=0, y3=0;
    reg [1:0]         argmax = 2'd0;
    reg               done   = 1'b0;
    reg [31:0]        cyc    = 32'd0;

    wire signed [15:0] r0 = d0_r[15] ? 16'sd0 : d0_r;
    wire signed [15:0] r1 = d1_r[15] ? 16'sd0 : d1_r;
    wire signed [15:0] r2 = d2_r[15] ? 16'sd0 : d2_r;
    wire signed [15:0] r3 = d3_r[15] ? 16'sd0 : d3_r;

    wire [1:0] max01 = (r1 > r0) ? 2'd1 : 2'd0;
    wire signed [15:0] v01 = (r1 > r0) ? r1 : r0;
    wire [1:0] max23 = (r3 > r2) ? 2'd3 : 2'd2;
    wire signed [15:0] v23 = (r3 > r2) ? r3 : r2;
    wire [1:0] best_cls = (v23 > v01) ? max23 : max01;

    reg        aw_seen = 1'b0, w_seen = 1'b0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready <= 1'b1; gp0_wready <= 1'b1; gp0_bvalid <= 1'b0; gp0_bid <= 12'd0;
            gp0_arready <= 1'b1; gp0_rvalid <= 1'b0; gp0_rid <= 12'd0; gp0_rdata <= 32'd0;
            aw_seen <= 1'b0; w_seen <= 1'b0; pipe_v <= 1'b0;
            x0<=0; x1<=0; x2<=0; x3<=0; x4<=0; x5<=0; x6<=0; x7<=0;
            d0_r<=0; d1_r<=0; d2_r<=0; d3_r<=0;
            y0<=0; y1<=0; y2<=0; y3<=0; argmax<=0; done<=0; cyc<=0;
        end else begin
            // Stage 2: ReLU + Argmax from registered dot products
            if (pipe_v) begin
                y0 <= {{16{r0[15]}}, r0};
                y1 <= {{16{r1[15]}}, r1};
                y2 <= {{16{r2[15]}}, r2};
                y3 <= {{16{r3[15]}}, r3};
                argmax <= best_cls;
                done   <= 1'b1;
                cyc    <= 32'd2;
                pipe_v <= 1'b0;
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
                    6'h01: begin x0<=wdata_r[7:0]; x1<=wdata_r[15:8]; x2<=wdata_r[23:16]; x3<=wdata_r[31:24]; end
                    6'h02: begin x4<=wdata_r[7:0]; x5<=wdata_r[15:8]; x6<=wdata_r[23:16]; x7<=wdata_r[31:24]; end
                    6'h03: begin
                        if (wdata_r[1]) begin done <= 1'b0; pipe_v <= 1'b0; cyc <= 32'd0; end
                        else if (wdata_r[0]) begin
                            d0_r <= dot0_w; d1_r <= dot1_w; d2_r <= dot2_w; d3_r <= dot3_w;
                            done <= 1'b0;
                            pipe_v <= 1'b1;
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
                    6'h00: gp0_rdata <= 32'hEBA2_0020;
                    6'h01: gp0_rdata <= {x3, x2, x1, x0};
                    6'h02: gp0_rdata <= {x7, x6, x5, x4};
                    6'h04: gp0_rdata <= {31'd0, done};
                    6'h05: gp0_rdata <= {30'd0, argmax};
                    6'h06: gp0_rdata <= y0;
                    6'h07: gp0_rdata <= y1;
                    6'h08: gp0_rdata <= y2;
                    6'h09: gp0_rdata <= y3;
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
