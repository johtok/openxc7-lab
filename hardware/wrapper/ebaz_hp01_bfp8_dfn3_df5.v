`default_nettype none
// Native DeepFilterNet3-Style ERB + GRU + Gain-Mask Audio Denoiser Overlay
// Design ID: 32'hEBA2_00C8 (ERB + GRU + 5-tap causal Q1.7 DF FIR on enhanced audio y=x*g)
//   - Reuses bfp8_dot4x16_sm_dsp32 (16 lanes x 4 k = 64 MAC/cyc, 32 DSP48E1!)
//   - 16 x (128 x 32b) weight BRAMs (exact 128/128 slots):
//       0..15   : W_enc (32 -> 32, ReLU)
//       16..79  : W_rz  (64 -> 32x2, sigmoid r & z)
//       80..95  : W_ni  (32 -> 32)
//       96..111 : W_nh  (32 -> 32, combined via r*nh + ni -> tanh)
//       112..127: W_g   (32 -> 32, sigmoid ERB gain mask)
//   - Streams 32 ERB frames x 32 bands (1,024 B in -> 1,024 B gain masks out)
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00C4
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): frames_done
//   0x1C (W): n_seqs    0x20 (W): total_beats (n_seqs * 128)
//   0x24 (W): w_slot (0..127)
//   0x2C (W): {16'd0, sh_g[3:0], sh_n[3:0], sh_rz[3:0], sh_enc[3:0]}
//   0x30 (W): bias_idx (0..191)   0x34 (W): bias_data (24b signed, auto-inc)
//   0x38 (W): lut_idx (0..255)    0x3C (W): {16'd0, tanh[7:0], sig[7:0]} (auto-inc)
//   0x80..0xBC (W): 16 x 32b weight words (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bfp8_dfn3_df5 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function [7:0] relu_q8;
        input signed [23:0] val;
        input [3:0] shift;
        reg [22:0] a;
        begin
            if (val[23]) relu_q8 = 8'd0;
            else begin
                a = val[22:0] >> shift;
                if (|a[22:7]) relu_q8 = 8'd127;
                else          relu_q8 = {1'b0, a[6:0]};
            end
        end
    endfunction

    function [7:0] clip_q4_4;
        input signed [23:0] val;
        input [3:0] shift;
        reg signed [23:0] s;
        begin
            s = val >>> shift;
            if (s > 24'sd127)       clip_q4_4 = 8'd127;
            else if (s < -24'sd128) clip_q4_4 = 8'h80;
            else                    clip_q4_4 = s[7:0];
        end
    endfunction

    function [7:0] tc_to_sm8;
        input signed [7:0] v;
        reg [7:0] mag;
        begin
            if (v[7]) begin
                mag = (~v) + 8'd1;
                tc_to_sm8 = {1'b1, mag[6:0]};
            end else begin
                tc_to_sm8 = {1'b0, v[6:0]};
            end
        end
    endfunction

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

    wire        hp1_arready, hp1_rvalid, hp1_rlast;
    wire [63:0] hp1_rdata;
    wire [1:0]  hp1_rresp;
    reg         hp1_arvalid = 1'b0;
    reg  [31:0] hp1_araddr  = 32'd0;
    reg  [5:0]  hp1_arid    = 6'd0;
    reg  [3:0]  hp1_arlen   = 4'd15;
    wire        hp1_rready;

    wire        hp0_awready, hp0_wready, hp0_bvalid;
    wire [1:0]  hp0_bresp;
    reg         hp0_awvalid = 1'b0, hp0_wvalid = 1'b0;
    reg  [31:0] hp0_awaddr  = 32'd0;
    reg  [63:0] hp0_wdata   = 64'd0;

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
        .SAXIHP0ACLK(fclk0_buf),
        .SAXIHP0AWID(6'd0), .SAXIHP0AWADDR(hp0_awaddr), .SAXIHP0AWLEN(4'd0),
        .SAXIHP0AWSIZE(3'd3), .SAXIHP0AWBURST(2'b01), .SAXIHP0AWLOCK(2'b00),
        .SAXIHP0AWCACHE(4'b0011), .SAXIHP0AWPROT(3'b000), .SAXIHP0AWQOS(4'd0),
        .SAXIHP0AWVALID(hp0_awvalid), .SAXIHP0AWREADY(hp0_awready),
        .SAXIHP0WID(6'd0), .SAXIHP0WDATA(hp0_wdata), .SAXIHP0WSTRB(8'hFF),
        .SAXIHP0WLAST(1'b1), .SAXIHP0WVALID(hp0_wvalid), .SAXIHP0WREADY(hp0_wready),
        .SAXIHP0BVALID(hp0_bvalid), .SAXIHP0BREADY(1'b1), .SAXIHP0BRESP(hp0_bresp),
        .SAXIHP0ARID(6'd0), .SAXIHP0ARADDR(32'd0), .SAXIHP0ARLEN(4'd0),
        .SAXIHP0ARSIZE(3'd3), .SAXIHP0ARBURST(2'b01), .SAXIHP0ARLOCK(2'b00),
        .SAXIHP0ARCACHE(4'b0011), .SAXIHP0ARPROT(3'b000), .SAXIHP0ARQOS(4'd0),
        .SAXIHP0ARVALID(1'b0), .SAXIHP0RREADY(1'b1),
        .SAXIHP1ACLK(fclk0_buf),
        .SAXIHP1ARID(hp1_arid), .SAXIHP1ARADDR(hp1_araddr), .SAXIHP1ARLEN(hp1_arlen),
        .SAXIHP1ARSIZE(3'd3), .SAXIHP1ARBURST(2'b01), .SAXIHP1ARLOCK(2'b00),
        .SAXIHP1ARCACHE(4'b0011), .SAXIHP1ARPROT(3'b000), .SAXIHP1ARQOS(4'd0),
        .SAXIHP1ARVALID(hp1_arvalid), .SAXIHP1ARREADY(hp1_arready),
        .SAXIHP1RDATA(hp1_rdata), .SAXIHP1RRESP(hp1_rresp),
        .SAXIHP1RLAST(hp1_rlast), .SAXIHP1RVALID(hp1_rvalid), .SAXIHP1RREADY(hp1_rready),
        .SAXIHP1AWID(6'd0), .SAXIHP1AWADDR(32'd0), .SAXIHP1AWLEN(4'd0),
        .SAXIHP1AWSIZE(3'd3), .SAXIHP1AWBURST(2'b01), .SAXIHP1AWLOCK(2'b00),
        .SAXIHP1AWCACHE(4'b0011), .SAXIHP1AWPROT(3'b000), .SAXIHP1AWQOS(4'd0),
        .SAXIHP1AWVALID(1'b0), .SAXIHP1WVALID(1'b0), .SAXIHP1BREADY(1'b1),
        .EMIOUART1RX(uart_rx), .EMIOUART1TX(uart_tx),
        .EMIOENET0GMIIRXCLK(eth_rxclk), .EMIOENET0GMIITXCLK(eth_txclk),
        .EMIOENET0GMIIRXDV(eth_rxdv),   .EMIOENET0GMIIRXD({4'b0000, eth_rxd}),
        .EMIOENET0GMIIRXER(1'b0),       .EMIOENET0GMIICOL(1'b0), .EMIOENET0GMIICRS(1'b0),
        .EMIOENET0GMIITXD(gem_txd),     .EMIOENET0GMIITXEN(eth_txen),
        .EMIOENET0MDIOI(mdio_in),       .EMIOENET0MDIOO(mdio_out),
        .EMIOENET0MDIOTN(mdio_tn),      .EMIOENET0MDIOMDC(eth_mdc),
        .EMIOGPIOI(gpio_in), .EMIOGPIOO(gpio_out), .EMIOGPIOTN(gpio_tn)
    );

    // Weight BRAMs: 16 x (128 x 32b) = 16 RAMB18E1
    reg  [31:0] wrd [0:15];
    reg  [6:0]  w_slot = 7'd0;
    wire [6:0]  eff_w_addr;
    wire        gp0_w_fire;
    wire [3:0]  gp0_w_lane;
    wire [31:0] gp0_w_val;

    genvar gl;
    generate
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_wbram
            (* ram_style = "block" *) reg [31:0] mem [0:127];
            always @(posedge fclk0_buf) begin
                if (gp0_w_fire && gp0_w_lane == gl[3:0]) mem[w_slot] <= gp0_w_val;
                wrd[gl] <= mem[eff_w_addr];
            end
        end
    endgenerate

    // Biases (192 x 24b): 0..31=enc, 32..95=rz, 96..127=ni, 128..159=nh, 160..191=g
    (* ram_style = "distributed" *) reg signed [23:0] b_mem [0:191];
    // LUTs (256 entries each)
    (* ram_style = "distributed" *) reg [7:0] sig_lut [0:255];
    (* ram_style = "distributed" *) reg signed [7:0] tanh_lut [0:255];

    // Frame buffer: 32 ERB bytes = 8 x 32b words
    reg [31:0] x_frm [0:7];
    reg [31:0] e_frm [0:7];
    reg [31:0] h_sm  [0:7];
    reg signed [7:0] h_tc [0:31];
    reg [7:0]  zr [0:31], zz [0:31];
    reg signed [23:0] ni_r [0:31], nh_r [0:31];
    function [7:0] df5_causal;
        input [7:0] y0, y1, y2, y3, y4;
        reg signed [15:0] e0, e1, e2, e3, e4, acc;
        begin
            // Pure shift-add causal Q1.7 taps: [-4, -1, 4, 14, 115] / 128 (0 DSPs!)
            e0 = $signed({8'd0, y0}); e1 = $signed({8'd0, y1}); e2 = $signed({8'd0, y2});
            e3 = $signed({8'd0, y3}); e4 = $signed({8'd0, y4});
            acc = ((e0 <<< 7) - (e0 <<< 4) + (e0 <<< 2) - e0)
                + ((e1 <<< 4) - (e1 <<< 1))
                + (e2 <<< 2)
                - e3
                - (e4 <<< 2);
            if (acc[15]) df5_causal = 8'd0;
            else if (acc > 16'sd16256) df5_causal = 8'd127;
            else df5_causal = acc[14:7];
        end
    endfunction

    function [7:0] mul_u7_q7;
        input [6:0] a, b;
        reg [13:0] s;
        begin
            // Pure LUT shift-add 7x7 -> >>7 (avoids wasting 8 DSP48E1s!)
            s = (b[0] ? {7'd0, a}      : 14'd0)
              + (b[1] ? {6'd0, a, 1'd0}: 14'd0)
              + (b[2] ? {5'd0, a, 2'd0}: 14'd0)
              + (b[3] ? {4'd0, a, 3'd0}: 14'd0)
              + (b[4] ? {3'd0, a, 4'd0}: 14'd0)
              + (b[5] ? {2'd0, a, 5'd0}: 14'd0)
              + (b[6] ? {1'd0, a, 6'd0}: 14'd0);
            mul_u7_q7 = {1'b0, s[13:7]};
        end
    endfunction

    reg [7:0]  g_out [0:31];
    reg [7:0]  y_cur [0:31];
    reg [7:0]  y_h1  [0:31], y_h2 [0:31], y_h3 [0:31], y_h4 [0:31];

    reg [31:0] x_base=0, y_base=0, n_seqs=0, total_beats=0;
    reg [3:0]  sh_enc=4'd9, sh_rz=4'd8, sh_n=4'd8, sh_g=4'd10;
    reg [7:0]  bias_idx=0, lut_idx=0;

    reg        busy=0, done=0, err=0, core_rst=0;
    reg [31:0] beats_issued=0, frames_done=0, total_frames=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // DMA frame loader: 4 x 64b beats = 32 bytes/frame
    reg [31:0] dm_hi=0;
    reg        dm_pend=0, frm_ready=0;
    reg [2:0]  x_wr_w=0;
    reg [4:0]  t_step=0;  // 0..31 frame index within sequence

    // FSM
    localparam PH_IDLE=4'd0, PH_ENC=4'd1, PH_RZ=4'd2, PH_NI=4'd3, PH_NH=4'd4,
               PH_UPD=4'd5, PH_GAIN=4'd6, PH_OUT=4'd7, PH_WAIT=4'd8;
    reg [3:0]  ph=PH_IDLE, next_ph=PH_IDLE;
    reg [1:0]  grp=0;
    reg [3:0]  kt=0;
    reg [3:0]  gap=0;
    reg [4:0]  upd_i=0;
    reg [1:0]  out_beat=0;
    reg [2:0]  df_i=0;
    reg [63:0] df_pkt=0;
    reg        df_send=0;
    reg        wb_aw_pend=0, wb_w_pend=0;

    assign eff_w_addr =
        (ph == PH_ENC)  ? {2'd0, grp[0], kt[2:0]} :
        (ph == PH_RZ)   ? (7'd16 + {grp, kt[3:0]}) :
        (ph == PH_NI)   ? (7'd80 + {3'd0, grp[0], kt[2:0]}) :
        (ph == PH_NH)   ? (7'd96 + {3'd0, grp[0], kt[2:0]}) :
                          (7'd112 + {3'd0, grp[0], kt[2:0]});

    wire is_last_kt = (ph == PH_RZ) ? (kt == 4'd15) : (kt == 4'd7);

    // 5-cycle datapath alignment
    reg [31:0] x_q=0;
    reg        sgn_d1=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [3:0]  p_d1=0, p_d2=0, p_d3=0, p_d4=0, p_d5=0;
    reg [1:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [511:0] w_sm = {
        wrd[15], wrd[14], wrd[13], wrd[12], wrd[11], wrd[10], wrd[9],  wrd[8],
        wrd[7],  wrd[6],  wrd[5],  wrd[4],  wrd[3],  wrd[2],  wrd[1],  wrd[0]
    };
    wire [27:0] x_mag = {x_q[30:24], x_q[22:16], x_q[14:8], x_q[6:0]};
    wire [3:0]  x_sgn = sgn_d1 ? {x_q[31], x_q[23], x_q[15], x_q[7]} : 4'd0;

    wire signed [17:0] sum_q [0:15];
    bfp8_dot4x16_sm_dsp32 u_dot (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x_mag), .x_sgn(x_sgn),
        .sum0(sum_q[0]),   .sum1(sum_q[1]),   .sum2(sum_q[2]),   .sum3(sum_q[3]),
        .sum4(sum_q[4]),   .sum5(sum_q[5]),   .sum6(sum_q[6]),   .sum7(sum_q[7]),
        .sum8(sum_q[8]),   .sum9(sum_q[9]),   .sum10(sum_q[10]), .sum11(sum_q[11]),
        .sum12(sum_q[12]), .sum13(sum_q[13]), .sum14(sum_q[14]), .sum15(sum_q[15])
    );

    reg signed [23:0] acc [0:15];
    reg               pq_v=0;
    reg [3:0]         pq_p=0;
    reg [1:0]         pq_g=0;
    reg signed [23:0] pq_val [0:15];

    // 3-stage GRU cell update pipeline
    reg               u1_v=0, u2_v=0;
    reg [4:0]         u1_i=0, u2_i=0;
    reg signed [7:0]  u1_r=0, u1_z=0, u1_h=0;
    reg signed [23:0] u1_ni=0, u1_nh=0;
    reg signed [7:0]  u2_z=0, u2_n=0, u2_h=0;

    // Bias base offset per phase
    wire [7:0] b_base = (p_d5 == PH_ENC) ? 8'd0 :
                        (p_d5 == PH_RZ)  ? 8'd32 :
                        (p_d5 == PH_NI)  ? 8'd96 :
                        (p_d5 == PH_NH)  ? 8'd128 : 8'd160;

    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    assign gp0_w_fire = aw_seen && w_seen && !gp0_bvalid && awaddr_r[7];
    assign gp0_w_lane = awaddr_r[5:2];
    assign gp0_w_val  = wdata_r;

    assign hp1_rready = !dm_pend && !frm_ready && busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    integer i;
    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; core_rst<=0;
            beats_issued<=0; frames_done<=0; total_frames<=0; cyc<=0;
            ar_inf<=0; b_out<=0; dm_hi<=0; dm_pend<=0; frm_ready<=0; x_wr_w<=0; t_step<=0;
            ph<=PH_IDLE; next_ph<=PH_IDLE; grp<=0; kt<=0; gap<=0; upd_i<=0; out_beat<=0;
            wb_aw_pend<=0; wb_w_pend<=0;
            sgn_d1<=0; v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            p_d1<=0; p_d2<=0; p_d3<=0; p_d4<=0; p_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; u1_v<=0; u2_v<=0;
            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
            for (i=0; i<32; i=i+1) h_tc[i] <= 8'sd0;
            for (i=0; i<8; i=i+1)  begin h_sm[i] <= 32'd0; e_frm[i] <= 32'd0; x_frm[i] <= 32'd0; end
        end else begin
            core_rst <= 1'b0;
            case ({aw_fire, hp0_bvalid})
                2'b10: b_out <= b_out + 5'd1;
                2'b01: if (b_out > 5'd0) b_out <= b_out - 5'd1;
                default: ;
            endcase
            if (hp0_bvalid && hp0_bresp != 2'b00) err <= 1'b1;

            if (busy) begin
                cyc <= cyc + 32'd1;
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

                // DMA load 1 ERB frame (4 beats = 8 x 32b words)
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    x_frm[x_wr_w] <= hp1_rdata[31:0];
                    x_wr_w  <= x_wr_w + 3'd1;
                    dm_hi   <= hp1_rdata[63:32];
                    dm_pend <= 1'b1;
                end else if (dm_pend) begin
                    x_frm[x_wr_w] <= dm_hi;
                    dm_pend <= 1'b0;
                    if (x_wr_w == 3'd7) begin x_wr_w <= 3'd0; frm_ready <= 1'b1; end
                    else x_wr_w <= x_wr_w + 3'd1;
                end

                // Select input word aligned to d1
                case (ph)
                    PH_ENC:  begin x_q <= x_frm[kt[2:0]]; sgn_d1 <= 1'b0; end
                    PH_RZ:   begin x_q <= (kt < 4'd8) ? e_frm[kt[2:0]] : h_sm[kt[2:0]]; sgn_d1 <= (kt >= 4'd8); end
                    PH_NI:   begin x_q <= e_frm[kt[2:0]]; sgn_d1 <= 1'b0; end
                    PH_NH:   begin x_q <= h_sm[kt[2:0]];  sgn_d1 <= 1'b1; end
                    PH_GAIN: begin x_q <= h_sm[kt[2:0]];  sgn_d1 <= 1'b1; end
                    default: begin x_q <= 32'd0; sgn_d1 <= 1'b0; end
                endcase

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (frm_ready && (frames_done < total_frames)) begin
                        if (t_step == 5'd0) begin
                            for (i=0; i<32; i=i+1) begin h_tc[i] <= 8'sd0; y_cur[i] <= 8'd0; y_h1[i] <= 8'd0; y_h2[i] <= 8'd0; y_h3[i] <= 8'd0; y_h4[i] <= 8'd0; end
                            for (i=0; i<8; i=i+1)  h_sm[i] <= 32'd0;
                        end
                        grp<=0; kt<=0; ph<=PH_ENC;
                    end
                    PH_ENC: begin
                        v_d1<=1; p_d1<=PH_ENC; g_d1<=grp; e_d1<=is_last_kt;
                        if (kt == 4'd7) begin
                            kt <= 4'd0;
                            if (grp == 2'd1) begin grp<=0; frm_ready<=0; gap<=4'd7; next_ph<=PH_RZ; ph<=PH_WAIT; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_RZ: begin
                        v_d1<=1; p_d1<=PH_RZ; g_d1<=grp; e_d1<=is_last_kt;
                        if (kt == 4'd15) begin
                            kt <= 4'd0;
                            if (grp == 2'd3) begin grp<=0; next_ph<=PH_NI; ph<=PH_NI; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_NI: begin
                        v_d1<=1; p_d1<=PH_NI; g_d1<=grp; e_d1<=is_last_kt;
                        if (kt == 4'd7) begin
                            kt <= 4'd0;
                            if (grp == 2'd1) begin grp<=0; ph<=PH_NH; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_NH: begin
                        v_d1<=1; p_d1<=PH_NH; g_d1<=grp; e_d1<=is_last_kt;
                        if (kt == 4'd7) begin
                            kt <= 4'd0;
                            if (grp == 2'd1) begin grp<=0; upd_i<=0; gap<=4'd7; next_ph<=PH_UPD; ph<=PH_WAIT; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_UPD: begin
                        if (upd_i == 5'd31) begin upd_i<=0; gap<=4'd4; next_ph<=PH_GAIN; ph<=PH_WAIT; end
                        else upd_i <= upd_i + 5'd1;
                    end
                    PH_GAIN: begin
                        v_d1<=1; p_d1<=PH_GAIN; g_d1<=grp; e_d1<=is_last_kt;
                        if (kt == 4'd7) begin
                            kt <= 4'd0;
                            if (grp == 2'd1) begin grp<=0; out_beat<=0; gap<=4'd7; next_ph<=PH_OUT; ph<=PH_WAIT; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 4'd1;
                    end
                    PH_OUT: begin
                        if (aw_fire) begin hp0_awvalid<=0; wb_aw_pend<=0; end
                        if (w_fire)  begin hp0_wvalid<=0;  wb_w_pend<=0;  end
                        if (!df_send) begin : b_df5_1lane
                            reg [4:0] bi;
                            reg [7:0] xb, yb, ob;
                            bi = {out_beat, df_i};
                            case (df_i[1:0])
                                2'd0: xb = x_frm[bi[4:2]][7:0];
                                2'd1: xb = x_frm[bi[4:2]][15:8];
                                2'd2: xb = x_frm[bi[4:2]][23:16];
                                default: xb = x_frm[bi[4:2]][31:24];
                            endcase
                            yb = mul_u7_q7(xb[6:0], g_out[bi][6:0]);
                            ob = df5_causal(yb, y_h1[bi], y_h2[bi], y_h3[bi], y_h4[bi]);
                            y_cur[bi] <= yb;
                            df_pkt <= {ob, df_pkt[63:8]};
                            if (df_i == 3'd7) begin df_i <= 3'd0; df_send <= 1'b1; end
                            else              df_i <= df_i + 3'd1;
                        end else if (!wb_aw_pend && !wb_w_pend) begin
                            hp0_wdata   <= df_pkt;
                            hp0_awaddr  <= hp0_awaddr + ((frames_done == 32'd0 && out_beat == 2'd0) ? 32'd0 : 32'd8);
                            hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                            wb_aw_pend  <= 1'b1; wb_w_pend  <= 1'b1;
                            df_send     <= 1'b0;
                            if (out_beat == 2'd3) begin
                                out_beat    <= 2'd0;
                                frames_done <= frames_done + 32'd1;
                                t_step      <= t_step + 5'd1;
                                for (i=0; i<32; i=i+1) begin
                                    if (t_step == 5'd31) begin
                                        y_h1[i] <= 8'd0; y_h2[i] <= 8'd0; y_h3[i] <= 8'd0; y_h4[i] <= 8'd0;
                                    end else begin
                                        y_h4[i] <= y_h3[i]; y_h3[i] <= y_h2[i]; y_h2[i] <= y_h1[i];
                                        y_h1[i] <= y_cur[i];
                                    end
                                end
                                ph <= PH_IDLE;
                            end else out_beat <= out_beat + 2'd1;
                        end
                    end
                    PH_WAIT: if (gap == 4'd0) ph <= next_ph; else gap <= gap - 4'd1;
                    default: ph <= PH_IDLE;
                endcase

                if (ph != PH_OUT) begin
                    if (aw_fire) begin hp0_awvalid<=0; wb_aw_pend<=0; end
                    if (w_fire)  begin hp0_wvalid<=0;  wb_w_pend<=0;  end
                end

                v_d2<=v_d1; p_d2<=p_d1; g_d2<=g_d1; e_d2<=e_d1;
                v_d3<=v_d2; p_d3<=p_d2; g_d3<=g_d2; e_d3<=e_d2;
                v_d4<=v_d3; p_d4<=p_d3; g_d4<=g_d3; e_d4<=e_d3;
                v_d5<=v_d4; p_d5<=p_d4; g_d5<=g_d4; e_d5<=e_d4;

                pq_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        for (i=0; i<16; i=i+1) pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]}) + b_mem[b_base + {2'd0, g_d5, 4'd0} + i[3:0]];
                        pq_v <= 1'b1; pq_p <= p_d5; pq_g <= g_d5;
                        for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                    end else begin
                        for (i=0; i<16; i=i+1) acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                if (pq_v) begin
                    case (pq_p)
                        PH_ENC: begin
                            for (i=0; i<4; i=i+1)
                                e_frm[{pq_g[0], i[1:0]}] <= {
                                    relu_q8(pq_val[i*4+3], sh_enc), relu_q8(pq_val[i*4+2], sh_enc),
                                    relu_q8(pq_val[i*4+1], sh_enc), relu_q8(pq_val[i*4+0], sh_enc)
                                };
                        end
                        PH_RZ: begin
                            case (pq_g)
                                2'd0: for (i=0; i<16; i=i+1) zr[i]    <= clip_q4_4(pq_val[i], sh_rz);
                                2'd1: for (i=0; i<16; i=i+1) zr[i+16] <= clip_q4_4(pq_val[i], sh_rz);
                                2'd2: for (i=0; i<16; i=i+1) zz[i]    <= clip_q4_4(pq_val[i], sh_rz);
                                2'd3: for (i=0; i<16; i=i+1) zz[i+16] <= clip_q4_4(pq_val[i], sh_rz);
                            endcase
                        end
                        PH_NI: for (i=0; i<16; i=i+1) ni_r[{pq_g[0], i[3:0]}] <= pq_val[i];
                        PH_NH: for (i=0; i<16; i=i+1) nh_r[{pq_g[0], i[3:0]}] <= pq_val[i];
                        PH_GAIN: for (i=0; i<16; i=i+1) g_out[{pq_g[0], i[3:0]}] <= sig_lut[clip_q4_4(pq_val[i], sh_g)];
                        default: ;
                    endcase
                end

                // 3-stage GRU cell update: n = tanh((ni + (r*nh)>>7)>>sh_n), h = ((127-z)*n + z*h)>>7
                u1_v <= (ph == PH_UPD);
                if (ph == PH_UPD) begin
                    u1_i  <= upd_i;
                    u1_r  <= $signed({1'b0, sig_lut[zr[upd_i]][6:0]});
                    u1_z  <= $signed({1'b0, sig_lut[zz[upd_i]][6:0]});
                    u1_ni <= ni_r[upd_i];
                    u1_nh <= nh_r[upd_i];
                    u1_h  <= h_tc[upd_i];
                end
                u2_v <= u1_v;
                if (u1_v) begin : b_u2
                    reg signed [31:0] prod;
                    reg signed [23:0] nacc;
                    prod = u1_r * u1_nh;
                    nacc = u1_ni + (prod >>> 7);
                    u2_n <= tanh_lut[clip_q4_4(nacc, sh_n)];
                    u2_z <= u1_z;
                    u2_h <= u1_h;
                    u2_i <= u1_i;
                end
                if (u2_v) begin : b_u3
                    reg signed [16:0] hp;
                    reg signed [7:0]  hc;
                    reg [7:0]         hsm;
                    hp = ((8'sd127 - u2_z) * u2_n + u2_z * u2_h) >>> 7;
                    if (hp > 17'sd127)       hc = 8'sd127;
                    else if (hp < -17'sd127) hc = -8'sd127;
                    else                     hc = hp[7:0];
                    h_tc[u2_i] <= hc;
                    hsm = tc_to_sm8(hc);
                    case (u2_i[1:0])
                        2'd0: h_sm[u2_i[4:2]][7:0]   <= hsm;
                        2'd1: h_sm[u2_i[4:2]][15:8]  <= hsm;
                        2'd2: h_sm[u2_i[4:2]][23:16] <= hsm;
                        2'd3: h_sm[u2_i[4:2]][31:24] <= hsm;
                    endcase
                end

                if (frames_done >= total_frames && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 && ph == PH_IDLE) begin
                    busy <= 1'b0; done <= 1'b1;
                    hp1_arvalid <= 1'b0; hp0_awvalid <= 1'b0; hp0_wvalid <= 1'b0;
                end
            end

            // GP0 slave
            if (gp0_awvalid && gp0_awready) begin awid_r<=gp0_awid; awaddr_r<=gp0_awaddr[7:0]; aw_seen<=1; gp0_awready<=0; end
            if (gp0_wvalid && gp0_wready) begin wdata_r<=gp0_wdata; w_seen<=1; gp0_wready<=0; end
            if (aw_seen && w_seen && !gp0_bvalid) begin
                if (awaddr_r[7]) begin
                    if (awaddr_r[5:2] == 4'd15) w_slot <= w_slot + 7'd1;
                end else begin
                    case (awaddr_r)
                        8'h04: x_base      <= wdata_r;
                        8'h08: y_base      <= wdata_r;
                        8'h1C: n_seqs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[6:0];
                        8'h2C: begin sh_enc<=wdata_r[3:0]; sh_rz<=wdata_r[7:4]; sh_n<=wdata_r[11:8]; sh_g<=wdata_r[15:12]; end
                        8'h30: bias_idx    <= wdata_r[7:0];
                        8'h34: begin
                            if (bias_idx < 8'd192) b_mem[bias_idx] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 8'd1;
                        end
                        8'h38: lut_idx <= wdata_r[7:0];
                        8'h3C: begin
                            sig_lut[lut_idx]  <= wdata_r[7:0];
                            tanh_lut[lut_idx] <= wdata_r[15:8];
                            lut_idx <= lut_idx + 8'd1;
                        end
                        8'h0C: if (wdata_r[0]) begin
                            busy<=1; done<=0; err<=0; core_rst<=1;
                            hp1_araddr<=x_base; hp1_arid<=0;
                            hp1_arlen <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr<=y_base; hp0_awvalid<=0; hp0_wvalid<=0;
                            frames_done<=0; total_frames<=n_seqs << 5; cyc<=0; ar_inf<=0; b_out<=0;
                            dm_pend<=0; frm_ready<=0; x_wr_w<=0; t_step<=0;
                            ph<=PH_IDLE; next_ph<=PH_IDLE; grp<=0; kt<=0; gap<=0; upd_i<=0; out_beat<=0; df_i<=0; df_send<=0;
                            wb_aw_pend<=0; wb_w_pend<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0; pq_v<=0; u1_v<=0; u2_v<=0;
                            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                            for (i=0; i<32; i=i+1) begin h_tc[i] <= 8'sd0; y_cur[i] <= 8'd0; y_h1[i] <= 8'd0; y_h2[i] <= 8'd0; y_h3[i] <= 8'd0; y_h4[i] <= 8'd0; end
                            for (i=0; i<8; i=i+1)  h_sm[i] <= 32'd0;
                        end
                        default: ;
                    endcase
                end
                aw_seen<=0; w_seen<=0; gp0_bid<=awid_r; gp0_bvalid<=1;
            end
            if (gp0_bvalid && gp0_bready) begin gp0_bvalid<=0; gp0_awready<=1; gp0_wready<=1; end

            if (gp0_arvalid && gp0_arready && !gp0_rvalid) begin
                gp0_rid <= gp0_arid;
                case (gp0_araddr[7:0])
                    8'h00: gp0_rdata <= 32'hEBA2_00C8;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= frames_done;
                    8'h1C: gp0_rdata <= n_seqs;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
