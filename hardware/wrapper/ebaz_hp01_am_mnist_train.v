`default_nettype none
// Amaranth-Generated Autonomous MNIST 784->32->10 Q8.8 On-FPGA Trainer (0xEBA2_00CF)
//   - Core ebaz_mnist_train generated directly by compiler/ebaz_ir_amaranth.py (TrainOp -> Amaranth -> RTLIL -> Verilog)
//   - 1,947 LUTs, 1,808 FFs, 5 DSP48E1, 27 RAMB18E1!
// GP0 Register Map:
//   0x00 (R): ID = 32'hEBA2_00CF
//   0x04 (W): x_idx (0..783)         0x08 (W): x_data[7:0] (auto-inc x_idx)
//   0x0C (W): {20'd0, label[3:0], 6'd0, train_en, start}
//   0x10 (R): {27'd0, pred[3:0], done_sticky}
//   0x14 (R): cyc (last run cycle count)
//   0x18 (W): w1_idx (0..25087)      0x1C (W): w1_data[15:0] (auto-inc w1_idx)
//   0x20 (W): w2_idx (0..319)        0x24 (W): w2_data[15:0] (auto-inc w2_idx)
module ebaz_hp01_am_mnist_train (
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
        .SAXIGP0ACLK(1'b0), .SAXIGP1ACLK(1'b0),
        .SAXIHP0ACLK(1'b0), .SAXIHP1ACLK(1'b0),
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
    reg        x_we = 1'b0;
    reg [9:0]  x_idx = 10'd0;
    reg [7:0]  x_data = 8'd0;
    reg        w1_we = 1'b0;
    reg [14:0] w1_idx = 15'd0;
    reg [15:0] w1_data = 16'd0;
    reg        w2_we = 1'b0;
    reg [8:0]  w2_idx = 9'd0;
    reg [15:0] w2_data = 16'd0;

    wire       tr_done;
    wire [3:0] tr_pred;
    reg        busy = 1'b0, done_sticky = 1'b0;
    reg [3:0]  pred_r = 4'd0;
    reg [31:0] cyc = 32'd0;

    ebaz_mnist_train u_core (
        .clk(fclk0_buf),
        .rst(~aresetn),
        .start(tr_start),
        .train_en(tr_train_en),
        .label(tr_label),
        .x_we(x_we),
        .x_waddr(x_idx),
        .x_wdata(x_data),
        .w1_init_we(w1_we),
        .w1_init_addr(w1_idx),
        .w1_init_data(w1_data),
        .w2_init_we(w2_we),
        .w2_init_addr(w2_idx),
        .w2_init_data(w2_data),
        .done(tr_done),
        .pred(tr_pred)
    );

    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;
    reg        aw_seen = 1'b0, w_seen = 1'b0;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            tr_start<=0; x_we<=0; w1_we<=0; w2_we<=0;
            busy<=0; done_sticky<=0; pred_r<=0; cyc<=0;
            x_idx<=0; w1_idx<=0; w2_idx<=0;
        end else begin
            tr_start <= 1'b0;
            x_we <= 1'b0;
            w1_we <= 1'b0;
            w2_we <= 1'b0;

            if (busy) begin
                cyc <= cyc + 32'd1;
                if (tr_done) begin
                    busy <= 1'b0;
                    done_sticky <= 1'b1;
                    pred_r <= tr_pred;
                end
            end

            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                case (awaddr_r)
                    8'h04: x_idx <= wdata_r[9:0];
                    8'h08: begin x_we <= 1'b1; x_data <= wdata_r[7:0]; x_idx <= x_idx + 10'd1; end
                    8'h0C: if (wdata_r[0]) begin
                        tr_start <= 1'b1;
                        tr_train_en <= wdata_r[1];
                        tr_label <= wdata_r[11:8];
                        busy <= 1'b1;
                        done_sticky <= 1'b0;
                        cyc <= 32'd0;
                    end
                    8'h18: w1_idx <= wdata_r[14:0];
                    8'h1C: begin w1_we <= 1'b1; w1_data <= wdata_r[15:0]; w1_idx <= w1_idx + 15'd1; end
                    8'h20: w2_idx <= wdata_r[8:0];
                    8'h24: begin w2_we <= 1'b1; w2_data <= wdata_r[15:0]; w2_idx <= w2_idx + 9'd1; end
                    default: ;
                endcase
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00CF;
                    8'h10: gp0_rdata <= {27'd0, pred_r, done_sticky};
                    8'h14: gp0_rdata <= cyc;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
