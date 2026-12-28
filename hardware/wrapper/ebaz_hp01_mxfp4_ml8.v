`default_nettype none
// End-to-End Dual-Port S_AXI_HP0+HP1 -> 8x Parallel MXFP4 (B=16) ML Layer Engine!
// Computes 8 real output neurons simultaneously (128 exact MXFP4 MACs = 256 OP/cyc, 0 DSP!):
//   - Load 8 x 64-bit real E2M1 weight rows W[0..7] via GP0 (0x40..0x7C) once per layer (<2 us)
//   - Stream 16-elem activation vectors X[t] from DDR3 over dual-port S_AXI_HP0+HP1!
//   - Supports real MLP / MobileNet PW1x1 / LSTM gate (i/f/g/o) layers + optional HW ReLU!
// Register map (0x4000_0000):
//   0x00       ID          (RO: 32'hEBA2_0044)
//   0x04       base_addr   (RW: 128B-aligned DDR3 phys addr)
//   0x08       num_bursts  (RW: total 128B activation bursts; HP0=N/2, HP1=N/2)
//   0x0C       ctrl        (WO: bit0=start, bit1=rst, bit2=relu_en)
//   0x10       status      (RO: bit0=busy, bit1=done, bit2=err)
//   0x14       cyc         (RO: FCLK0 cycles)
//   0x18       vecs_done   (RO: 16-elem activation vectors accumulated)
//   0x1C       csum_x      (RO: XOR of all streamed X[31:0])
//   0x20..0x3C acc[0..7]   (RO: 8 exact signed 32-bit neuron accumulators, optional ReLU)
//   0x40..0x7C W[0..7]     (WO: lo/hi 32b words for 8 weight rows, 16x E2M1 each)
module ebaz_hp01_mxfp4_ml8 (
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

    // S_AXI_HP0 & S_AXI_HP1 (activation stream X[t])
    reg  [31:0] hp0_araddr = 32'd0, hp1_araddr = 32'd0;
    reg  [5:0]  hp0_arid   = 6'd0,  hp1_arid   = 6'd0;
    reg         hp0_arvalid = 1'b0, hp1_arvalid = 1'b0;
    wire        hp0_arready, hp1_arready;
    wire [63:0] hp0_rdata, hp1_rdata;
    wire [1:0]  hp0_rresp, hp1_rresp;
    wire        hp0_rlast, hp1_rlast, hp0_rvalid, hp1_rvalid;
    wire        hp0_rready, hp1_rready;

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
        .SAXIHP0ARID(hp0_arid), .SAXIHP0ARADDR(hp0_araddr),
        .SAXIHP0ARLEN(4'd15), .SAXIHP0ARSIZE(3'b011), .SAXIHP0ARBURST(2'b01),
        .SAXIHP0ARLOCK(2'b00), .SAXIHP0ARCACHE(4'b0011), .SAXIHP0ARPROT(3'b000), .SAXIHP0ARQOS(4'b0000),
        .SAXIHP0ARVALID(hp0_arvalid), .SAXIHP0ARREADY(hp0_arready),
        .SAXIHP0RDATA(hp0_rdata), .SAXIHP0RRESP(hp0_rresp),
        .SAXIHP0RLAST(hp0_rlast), .SAXIHP0RVALID(hp0_rvalid), .SAXIHP0RREADY(hp0_rready),
        .SAXIHP0AWVALID(1'b0), .SAXIHP0WVALID(1'b0), .SAXIHP0BREADY(1'b0),
        .SAXIHP0RDISSUECAP1EN(1'b1), .SAXIHP0WRISSUECAP1EN(1'b0),
        .SAXIHP1ACLK(fclk0_buf),
        .SAXIHP1ARID(hp1_arid), .SAXIHP1ARADDR(hp1_araddr),
        .SAXIHP1ARLEN(4'd15), .SAXIHP1ARSIZE(3'b011), .SAXIHP1ARBURST(2'b01),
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

    // 8 x 64-bit real MXFP4 weight rows (16 x E2M1 per neuron, 128 weights total!)
    reg [63:0] w_reg [0:7];

    // Dual-port activation stream: round-robin consume HP0 and HP1 into 8 parallel engines
    // (1 beat per cycle accepted with zero skew deadlock via RREADY tie-high + 1-beat skid!)
    reg [63:0] sk_buf = 64'd0;
    reg        sk_val = 1'b0;
    reg [31:0] base_addr  = 32'd0;
    reg [31:0] num_bursts = 32'd512;
    reg [31:0] ar0_left=0, r0_left=0, ar1_left=0, r1_left=0;
    reg [3:0]  inf0=0, inf1=0;
    reg [31:0] vecs_done=0, cyc=0, csum_x=0;
    reg signed [31:0] acc [0:7];
    reg        busy=0, done=0, err=0, core_rst=0, relu_en=0;
    reg        pipe_d1=0, pipe_d2=0;

    // Arbitrate HP0 / HP1 cleanly: accept both if both valid (put HP1 into skid buffer!)
    assign hp0_rready = busy && !sk_val;
    assign hp1_rready = busy && !sk_val;
    wire rx0 = hp0_rvalid && hp0_rready;
    wire rx1 = hp1_rvalid && hp1_rready;
    wire feed_v = busy && (sk_val || rx0 || rx1);
    wire [63:0] x_vec = sk_val ? sk_buf : (rx0 ? hp0_rdata : hp1_rdata);

    wire ar0_fire = busy && hp0_arvalid && hp0_arready;
    wire r0_fire  = rx0 && hp0_rlast;
    wire ar1_fire = busy && hp1_arvalid && hp1_arready;
    wire r1_fire  = rx1 && hp1_rlast;

    // 8x Parallel MXFP4 B=16 dot-product engines (128 MACs = 256 OP/cyc, 0 DSP48E1!)
    wire signed [15:0] sum_q [0:7];
    wire signed [9:0]  exp_o [0:7];
    wire mx_en = feed_v || pipe_d1;

    genvar g;
    generate
        for (g = 0; g < 8; g = g + 1) begin : g_ml
            mxfp4_dot_blk #(.B(16)) u_blk (
                .clk(fclk0_buf),
                .rst(!aresetn || core_rst),
                .en(mx_en),
                .exp_a(8'd127), .exp_b(8'd127),
                .a_vec(w_reg[g]), .b_vec(x_vec),
                .sum_q42(sum_q[g]), .exp_out(exp_o[g])
            );
        end
    endgenerate

    reg        aw_seen=0, w_seen=0;
    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    integer i;

    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp0_arvalid<=0; hp0_araddr<=0; hp0_arid<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0;
            busy<=0; done<=0; err<=0; core_rst<=0; relu_en<=0; sk_val<=0; sk_buf<=0;
            ar0_left<=0; r0_left<=0; ar1_left<=0; r1_left<=0; inf0<=0; inf1<=0;
            vecs_done<=0; cyc<=0; csum_x<=0; pipe_d1<=0; pipe_d2<=0;
            for (i=0; i<8; i=i+1) begin acc[i]<=32'sd0; w_reg[i]<=64'd0; end
        end else begin
            core_rst <= 1'b0;
            if (busy) begin
                cyc <= cyc + 32'd1;

                // HP0 AR FSM (4 outstanding)
                case ({ar0_fire, r0_fire})
                    2'b10: inf0 <= inf0 + 4'd1;
                    2'b01: inf0 <= inf0 - 4'd1;
                    default: ;
                endcase
                if (ar0_fire) begin
                    ar0_left   <= ar0_left - 32'd1;
                    hp0_araddr <= hp0_araddr + 32'd256;
                    hp0_arid   <= (hp0_arid + 6'd1) & 6'd3;
                    if (ar0_left <= 32'd1 || (inf0 + (r0_fire ? 4'd0 : 4'd1)) >= 4'd4)
                        hp0_arvalid <= 1'b0;
                end else if (!hp0_arvalid && ar0_left > 32'd0 && inf0 < 4'd4)
                    hp0_arvalid <= 1'b1;

                // HP1 AR FSM (4 outstanding)
                case ({ar1_fire, r1_fire})
                    2'b10: inf1 <= inf1 + 4'd1;
                    2'b01: inf1 <= inf1 - 4'd1;
                    default: ;
                endcase
                if (ar1_fire) begin
                    ar1_left   <= ar1_left - 32'd1;
                    hp1_araddr <= hp1_araddr + 32'd256;
                    hp1_arid   <= (hp1_arid + 6'd1) & 6'd3;
                    if (ar1_left <= 32'd1 || (inf1 + (r1_fire ? 4'd0 : 4'd1)) >= 4'd4)
                        hp1_arvalid <= 1'b0;
                end else if (!hp1_arvalid && ar1_left > 32'd0 && inf1 < 4'd4)
                    hp1_arvalid <= 1'b1;

                // Skid buffer when BOTH HP0 & HP1 deliver on the same cycle
                if (sk_val) begin
                    sk_val <= 1'b0;
                end else if (rx0 && rx1) begin
                    sk_buf <= hp1_rdata;
                    sk_val <= 1'b1;
                end
                if (feed_v) csum_x <= csum_x ^ x_vec[31:0];
                if ((rx0 && hp0_rresp != 2'b00) || (rx1 && hp1_rresp != 2'b00)) err <= 1'b1;

                // 2-stage pipeline tracking -> accumulate all 8 neurons in parallel!
                pipe_d1 <= feed_v;
                pipe_d2 <= pipe_d1;
                if (pipe_d2) begin
                    for (i=0; i<8; i=i+1)
                        acc[i] <= acc[i] + {{16{sum_q[i][15]}}, sum_q[i]};
                    vecs_done <= vecs_done + 32'd1;
                end

                if (r0_fire && r0_left > 32'd0) r0_left <= r0_left - 32'd1;
                if (r1_fire && r1_left > 32'd0) r1_left <= r1_left - 32'd1;

                if (r0_left == 32'd0 && r1_left == 32'd0 && !sk_val && !pipe_d1 && !pipe_d2) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                    hp0_arvalid <= 1'b0;
                    hp1_arvalid <= 1'b0;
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
                if (awaddr_r[7:6] == 2'b01) begin
                    // 0x40..0x7C: W[0..7] lo/hi 32-bit words
                    if (awaddr_r[2] == 1'b0) w_reg[awaddr_r[5:3]][31:0]  <= wdata_r;
                    else                     w_reg[awaddr_r[5:3]][63:32] <= wdata_r;
                end else begin
                    case (awaddr_r[7:2])
                        6'h01: base_addr  <= wdata_r;
                        6'h02: num_bursts <= wdata_r;
                        6'h03: begin
                            if (wdata_r[1]) begin
                                busy<=0; done<=0; err<=0; core_rst<=1; sk_val<=0;
                                hp0_arvalid<=0; hp1_arvalid<=0;
                                cyc<=0; vecs_done<=0; csum_x<=0; pipe_d1<=0; pipe_d2<=0;
                                for (i=0; i<8; i=i+1) acc[i]<=32'sd0;
                            end else if (wdata_r[0] && !busy) begin
                                busy<=1; done<=0; err<=0; core_rst<=1; relu_en<=wdata_r[2]; sk_val<=0;
                                hp0_araddr<=base_addr;           hp0_arid<=0; hp0_arvalid<=1;
                                hp1_araddr<=base_addr + 32'd128; hp1_arid<=0; hp1_arvalid<=1;
                                ar0_left <= num_bursts >> 1; r0_left <= num_bursts >> 1; inf0 <= 0;
                                ar1_left <= num_bursts >> 1; r1_left <= num_bursts >> 1; inf1 <= 0;
                                vecs_done<=0; cyc<=0; csum_x<=0; pipe_d1<=0; pipe_d2<=0;
                                for (i=0; i<8; i=i+1) acc[i]<=32'sd0;
                            end
                        end
                        default: ;
                    endcase
                end
                gp0_bid<=awid_r; gp0_bvalid<=1; aw_seen<=0; w_seen<=0;
            end
            if (gp0_bvalid && gp0_bready) begin
                gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1;
            end
            if (gp0_arvalid && gp0_arready) begin
                gp0_arready<=0; gp0_rid<=gp0_arid; gp0_rvalid<=1;
                if (gp0_araddr[7:5] == 3'b001) begin
                    // 0x20..0x3C: acc[0..7] with optional hardware ReLU!
                    gp0_rdata <= (relu_en && acc[gp0_araddr[4:2]][31]) ? 32'd0 : acc[gp0_araddr[4:2]];
                end else begin
                    case (gp0_araddr[7:2])
                        6'h00: gp0_rdata <= 32'hEBA2_0044;
                        6'h01: gp0_rdata <= base_addr;
                        6'h02: gp0_rdata <= num_bursts;
                        6'h04: gp0_rdata <= {29'd0, err, done, busy};
                        6'h05: gp0_rdata <= cyc;
                        6'h06: gp0_rdata <= vecs_done;
                        6'h07: gp0_rdata <= csum_x;
                        default: gp0_rdata <= 32'hDEAD_BEEF;
                    endcase
                end
            end else if (gp0_rvalid && gp0_rready) begin
                gp0_rvalid<=0; gp0_arready<=1;
            end
        end
    end
endmodule
`default_nettype wire
