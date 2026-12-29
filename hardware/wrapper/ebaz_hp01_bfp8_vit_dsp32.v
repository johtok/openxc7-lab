`default_nettype none
// Native TinyViT Self-Attention FPGA Overlay (T=16, D=32, Single-Head Q/K/V + exp-LUT Softmax + PV + O-proj + pow2 Residual + ReLU + Mean-Pool CLS)
// Design ID: 32'hEBA2_00CD
//   - Reuses bfp8_dot4x16_sm_dsp32 (16 lanes x 4 k = 64 MAC/cyc, 32 DSP48E1!)
//   - Weight BRAMs: 16 x (128 x 32b) = 16 RAMB18E1 (72/128 slots used):
//       0..15  : Wq (32 -> 32)
//       16..31 : Wk (32 -> 32)
//       32..47 : Wv (32 -> 32)
//       48..63 : Wo (32 -> 32)
//       64..71 : Wc (32 -> 10, lanes 10..15 zeroed)
//   - Dynamic K/V BRAMs: 16 x (16 x 32b) each (reuse u_dot for Q*K^T and P*V!)
//       k_bram[lane=s][kt=0..7] : 4 packed SM8 bytes of K[s, 4*kt..4*kt+3]
//       v_bram[lane=d][kt=0..7] : 4 packed SM8 bytes of V[4*kt..4*kt+3, d] (lower 16 dims at kt=0..3, upper 16 at kt=4..7)
//
// GP0 register map:
//   0x00 (R): ID = 32'hEBA2_00CD
//   0x04 (W): x_base    0x08 (W): y_base    0x0C (W): bit0 = start
//   0x10 (R): status    0x14 (R): cyc       0x18 (R): imgs_done
//   0x1C (W): n_imgs    0x20 (W): total_beats (n_imgs * 64)
//   0x24 (W): w_slot (0..127)
//   0x2C (W): {8'd0, sh_res[3:0], sh_o[3:0], sh_s[3:0], sh_v[3:0], sh_k[3:0], sh_q[3:0]}
//   0x30 (W): bias_idx (0..9)     0x34 (W): ibc data (24b signed, auto-inc)
//   0x38 (W): lut_idx (0..255)    0x3C (W): exp_lut data (8b unsigned, auto-inc)
//   0x40 (W): pos_idx (0..127)    0x44 (W): pos_mem word (4 packed i8 bytes, auto-inc)
//   0x80..0xBC (W): 16 x 32b weight words (lanes 0..15); 0xBC auto-inc w_slot!
module ebaz_hp01_bfp8_vit_dsp32 (
    input  wire       uart_rx,
    output wire       uart_tx,
    input  wire       eth_rxclk, eth_txclk, eth_rxdv,
    input  wire [3:0] eth_rxd,
    output wire [3:0] eth_txd,
    output wire       eth_txen, eth_mdc,
    inout  wire       eth_mdio,
    inout  wire [1:0] led
);
    function signed [7:0] clip_i7_24;
        input signed [23:0] val;
        input [3:0] shift;
        reg signed [23:0] s;
        begin
            s = val >>> shift;
            if (s > 24'sd127)       clip_i7_24 = 8'sd127;
            else if (s < -24'sd127) clip_i7_24 = -8'sd127;
            else                    clip_i7_24 = s[7:0];
        end
    endfunction

    function [7:0] clip_u7_res;
        input signed [23:0] acc_val;
        input [3:0] shift_o;
        input signed [7:0] xp_val;
        input [3:0] shift_r;
        reg signed [23:0] o_s, r_s, y_s;
        begin
            o_s = acc_val >>> shift_o;
            r_s = $signed({{16{xp_val[7]}}, xp_val}) >>> shift_r;
            y_s = o_s + r_s;
            if (y_s[23])          clip_u7_res = 8'd0;
            else if (y_s > 24'sd127) clip_u7_res = 8'd127;
            else                  clip_u7_res = y_s[7:0];
        end
    endfunction

    function signed [7:0] clip_i7_add;
        input [7:0] x_u8;
        input signed [7:0] p_i8;
        reg signed [9:0] s;
        begin
            s = $signed({2'b00, x_u8}) + $signed({{2{p_i8[7]}}, p_i8});
            if (s > 10'sd127)       clip_i7_add = 8'sd127;
            else if (s < -10'sd127) clip_i7_add = -8'sd127;
            else                    clip_i7_add = s[7:0];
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

    function [31:0] tc4_to_sm4;
        input [31:0] w;
        begin
            tc4_to_sm4 = {
                tc_to_sm8(w[31:24]),
                tc_to_sm8(w[23:16]),
                tc_to_sm8(w[15:8]),
                tc_to_sm8(w[7:0])
            };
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

    // Dynamic K/V BRAMs: 16 x (16 x 32b)
    reg  [31:0] krd [0:15];
    reg  [31:0] vrd [0:15];
    wire [2:0]  kv_rd_addr;
    reg         k_we = 1'b0;
    reg  [3:0]  k_wlane = 4'd0;
    reg  [2:0]  k_waddr = 3'd0;
    reg  [31:0] k_wdata = 32'd0;
    reg         v_we = 1'b0;
    reg  [2:0]  v_waddr = 3'd0;
    reg  [1:0]  v_wbyte = 2'd0;
    reg  [7:0]  v_wdata [0:15];

    genvar gl;
    generate
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_wbram
            (* ram_style = "block" *) reg [31:0] mem [0:127];
            always @(posedge fclk0_buf) begin
                if (gp0_w_fire && gp0_w_lane == gl[3:0]) mem[w_slot] <= gp0_w_val;
                wrd[gl] <= mem[eff_w_addr];
            end
        end
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_kbram
            (* ram_style = "block" *) reg [31:0] kmem [0:15];
            always @(posedge fclk0_buf) begin
                if (k_we && k_wlane == gl[3:0]) kmem[{1'b0, k_waddr}] <= k_wdata;
                krd[gl] <= kmem[{1'b0, kv_rd_addr}];
            end
        end
        for (gl = 0; gl < 16; gl = gl + 1) begin : g_vbram
            (* ram_style = "distributed" *) reg [7:0] vb0 [0:7];
            (* ram_style = "distributed" *) reg [7:0] vb1 [0:7];
            (* ram_style = "distributed" *) reg [7:0] vb2 [0:7];
            (* ram_style = "distributed" *) reg [7:0] vb3 [0:7];
            always @(posedge fclk0_buf) begin
                if (v_we) begin
                    case (v_wbyte)
                        2'd0: vb0[v_waddr] <= v_wdata[gl];
                        2'd1: vb1[v_waddr] <= v_wdata[gl];
                        2'd2: vb2[v_waddr] <= v_wdata[gl];
                        2'd3: vb3[v_waddr] <= v_wdata[gl];
                    endcase
                end
                vrd[gl] <= {vb3[kv_rd_addr], vb2[kv_rd_addr], vb1[kv_rd_addr], vb0[kv_rd_addr]};
            end
        end
    endgenerate

    // Positional embedding (128 x 32b = 16 tokens x 32 i8 dims)
    (* ram_style = "block" *) reg [31:0] pos_mem [0:127];
    reg  [31:0] pos_rd = 32'd0;
    reg  [6:0]  pos_idx = 7'd0;
    wire        gp0_pos_we;

    // Input Xp buffer (128 x 32b = 16 tokens x 32 i8 dims)
    (* ram_style = "block" *) reg [31:0] xp_mem [0:127];
    reg  [31:0] xp_rd = 32'd0;
    wire        xp_we;
    wire [6:0]  xp_waddr;
    wire [31:0] xp_wdata;
    wire [6:0]  xp_raddr;

    // Biases (10 x 24b signed), exp LUT (256 x 8b unsigned)
    (* ram_style = "distributed" *) reg signed [23:0] b_mem [0:9];
    (* ram_style = "distributed" *) reg [7:0] exp_lut [0:255];

    // Small per-token buffers (registers)
    reg [31:0] q_sm  [0:7];   // 32 dims of current Q[t] in SM8
    reg [31:0] c_sm  [0:7];   // 32 dims of current C[t] in SM8
    reg [31:0] p_sm  [0:3];   // 16 softmax weights P[t, 0..15] (u8, 0..127)
    reg [31:0] ym_sm [0:7];   // 32 dims of mean-pooled Ym (u8, 0..127)
    reg [10:0] ym_sum [0:31]; // sum of Y[t, d] over t=0..15 (max 2032)
    reg signed [23:0] s_row [0:15];
    reg signed [23:0] s_max = 24'sd0;
    reg [7:0]  e_row [0:15];
    reg [11:0] e_sum = 12'd0;
    reg signed [23:0] k_tmp [0:15];
    reg [31:0] xp_row [0:7];  // buffered Xp[t] for residual add

    // Divider state for P[s] = (E[s] * 127) / e_sum (14-bit unsigned)
    reg [3:0]  div_s = 4'd0;
    reg [3:0]  div_b = 4'd0;
    reg [13:0] div_num = 14'd0;
    reg [13:0] div_quo = 14'd0;
    reg [12:0] div_rem = 13'd0;
    reg        div_busy = 1'b0;

    // Classifier result
    reg signed [23:0] cls_logits [0:9];
    reg [3:0]  arg_i = 4'd0;
    reg signed [23:0] max_logit = 24'sd0;
    reg [3:0]  pred_cls = 4'd0;

    // Config regs
    reg [31:0] x_base=0, y_base=0, n_imgs=0, total_beats=0;
    reg [3:0]  sh_q=4'd8, sh_k=4'd8, sh_v=4'd8, sh_s=4'd9, sh_o=4'd8, sh_res=4'd5;
    reg [3:0]  bias_idx=0;
    reg [7:0]  lut_idx=0;

    reg        busy=0, done=0, err=0, core_rst=0;
    reg [31:0] beats_issued=0, imgs_done=0, cyc=0;
    reg [3:0]  ar_inf=0;
    reg [4:0]  b_out=0;

    // DMA image loader: 64 x 64b beats = 128 x 32b words = 512 B
    reg [31:0] dm_hi=0;
    reg        dm_pend=0, img_ready=0;
    reg [6:0]  x_wr_w=0;
    reg [31:0] x_dm_wd=0;
    reg        x_dm_we=0;
    reg [6:0]  x_dm_addr=0;

    // FSM
    localparam PH_IDLE   = 4'd0,
               PH_K      = 4'd1,
               PH_KST    = 4'd2,
               PH_V      = 4'd3,
               PH_XP_RD  = 4'd4,
               PH_Q      = 4'd5,
               PH_SCORE  = 4'd6,
               PH_SM_MAX = 4'd7,
               PH_SM_EXP = 4'd8,
               PH_SM_DIV = 4'd9,
               PH_CTX    = 4'd10,
               PH_O      = 4'd11,
               PH_CLS    = 4'd12,
               PH_ARG    = 4'd13,
               PH_OUT    = 4'd14,
               PH_WAIT   = 4'd15;
    reg [3:0]  ph=PH_IDLE, next_ph=PH_IDLE;
    reg [3:0]  t_idx=0;   // 0..15 token index
    reg [1:0]  grp=0;
    reg [2:0]  kt=0;
    reg [3:0]  gap=0;
    reg [3:0]  sm_i=0;
    reg [1:0]  kst_i=0;
    reg        kst_g=0;
    reg [2:0]  xpr_i=0;
    reg [1:0]  xpr_v=0;
    reg        wb_aw_pend=0, wb_w_pend=0;

    // Separate DMA write path for xp_mem (writes qXp = clip(qX + pos))
    assign xp_we    = x_dm_we;
    assign xp_waddr = x_dm_addr;
    assign xp_wdata = {
        clip_i7_add(x_dm_wd[31:24], pos_rd[31:24]),
        clip_i7_add(x_dm_wd[23:16], pos_rd[23:16]),
        clip_i7_add(x_dm_wd[15:8],  pos_rd[15:8]),
        clip_i7_add(x_dm_wd[7:0],   pos_rd[7:0])
    };
    assign xp_raddr = (ph == PH_XP_RD) ? {t_idx, xpr_i} :
                      (ph == PH_CLS)   ? 7'd0 :
                                         {t_idx, kt};

    always @(posedge fclk0_buf) begin
        if (gp0_pos_we) pos_mem[pos_idx] <= gp0_w_val;
        pos_rd <= pos_mem[gp0_pos_we ? pos_idx : x_wr_w];
    end

    always @(posedge fclk0_buf) begin
        if (xp_we) xp_mem[xp_waddr] <= xp_wdata;
        xp_rd <= xp_mem[xp_raddr];
    end

    // Weight/K/V BRAM read addresses
    assign eff_w_addr =
        (ph == PH_K)   ? (7'd16 + {3'd0, grp[0], kt}) :
        (ph == PH_V)   ? (7'd32 + {3'd0, grp[0], kt}) :
        (ph == PH_Q)   ? {3'd0, grp[0], kt} :
        (ph == PH_O)   ? (7'd48 + {3'd0, grp[0], kt}) :
        (ph == PH_CLS) ? (7'd64 + {4'd0, kt}) : 7'd0;
    assign kv_rd_addr = (ph == PH_CTX) ? {grp[0], kt[1:0]} : kt;

    wire is_last_kt = (ph == PH_CTX) ? (kt == 3'd3) : (kt == 3'd7);

    // 5-cycle datapath alignment
    reg [2:0]  kt_d1=0;
    reg        v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg [3:0]  p_d1=0, p_d2=0, p_d3=0, p_d4=0, p_d5=0;
    reg [1:0]  g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg [3:0]  t_d1=0, t_d2=0, t_d3=0, t_d4=0, t_d5=0;
    reg        e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [511:0] w_sel =
        (p_d1 == PH_SCORE) ? {
            krd[15], krd[14], krd[13], krd[12], krd[11], krd[10], krd[9],  krd[8],
            krd[7],  krd[6],  krd[5],  krd[4],  krd[3],  krd[2],  krd[1],  krd[0]
        } :
        (p_d1 == PH_CTX) ? {
            vrd[15], vrd[14], vrd[13], vrd[12], vrd[11], vrd[10], vrd[9],  vrd[8],
            vrd[7],  vrd[6],  vrd[5],  vrd[4],  vrd[3],  vrd[2],  vrd[1],  vrd[0]
        } : {
            wrd[15], wrd[14], wrd[13], wrd[12], wrd[11], wrd[10], wrd[9],  wrd[8],
            wrd[7],  wrd[6],  wrd[5],  wrd[4],  wrd[3],  wrd[2],  wrd[1],  wrd[0]
        };

    // Combinational x_word aligned to d1 (exact same cycle as wrd/krd/vrd/xp_rd!)
    wire [31:0] x_word =
        (p_d1 == PH_K || p_d1 == PH_V || p_d1 == PH_Q) ? tc4_to_sm4(xp_rd) :
        (p_d1 == PH_SCORE)                             ? q_sm[kt_d1] :
        (p_d1 == PH_CTX)                               ? p_sm[kt_d1[1:0]] :
        (p_d1 == PH_O)                                 ? c_sm[kt_d1] :
        (p_d1 == PH_CLS)                               ? ym_sm[kt_d1] : 32'd0;
    wire x_is_signed = (p_d1 != PH_CTX) && (p_d1 != PH_CLS);
    wire [27:0] x_mag = {x_word[30:24], x_word[22:16], x_word[14:8], x_word[6:0]};
    wire [3:0]  x_sgn = x_is_signed ? {x_word[31], x_word[23], x_word[15], x_word[7]} : 4'd0;

    wire signed [17:0] sum_q [0:15];
    bfp8_dot4x16_sm_dsp32 u_dot (
        .clk(fclk0_buf), .rst(core_rst), .en(1'b1),
        .w_sm(w_sel), .x_mag(x_mag), .x_sgn(x_sgn),
        .sum0(sum_q[0]),   .sum1(sum_q[1]),   .sum2(sum_q[2]),   .sum3(sum_q[3]),
        .sum4(sum_q[4]),   .sum5(sum_q[5]),   .sum6(sum_q[6]),   .sum7(sum_q[7]),
        .sum8(sum_q[8]),   .sum9(sum_q[9]),   .sum10(sum_q[10]), .sum11(sum_q[11]),
        .sum12(sum_q[12]), .sum13(sum_q[13]), .sum14(sum_q[14]), .sum15(sum_q[15])
    );

    reg signed [23:0] acc [0:15];
    reg               pq_v=0;
    reg [3:0]         pq_p=0;
    reg [1:0]         pq_g=0;
    reg [3:0]         pq_t=0;
    reg signed [23:0] pq_val [0:15];

    // GP0 slave decode
    reg [11:0] awid_r=0;
    reg [7:0]  awaddr_r=0;
    reg [31:0] wdata_r=0;
    reg        aw_seen=0, w_seen=0;

    wire gp0_do_w = aw_seen && w_seen && !gp0_bvalid;
    assign gp0_w_fire = gp0_do_w && awaddr_r[7];
    assign gp0_w_lane = awaddr_r[5:2];
    assign gp0_w_val  = wdata_r;
    assign gp0_pos_we = gp0_do_w && !awaddr_r[7] && (awaddr_r == 8'h44);

    // HP1 ready: accept DMA word while not holding pending hi-word and not already holding a full image
    assign hp1_rready = !dm_pend && !img_ready && busy;
    wire rx1     = hp1_rvalid && hp1_rready;
    wire ar_fire = hp1_arvalid && hp1_arready;
    wire aw_fire = hp0_awvalid && hp0_awready;
    wire w_fire  = hp0_wvalid && hp0_wready;

    // Helper wires for restoring divider step
    wire [13:0] div_rem_next = {div_rem[12:0], div_num[13]};
    wire        div_ge       = (div_rem_next >= {2'b00, e_sum});

    integer i;
    always @(posedge fclk0_buf) begin
        if (!aresetn) begin
            gp0_awready<=1; gp0_wready<=1; gp0_bvalid<=0; gp0_bid<=0;
            gp0_arready<=1; gp0_rvalid<=0; gp0_rid<=0; gp0_rdata<=0;
            aw_seen<=0; w_seen<=0;
            hp1_arvalid<=0; hp1_araddr<=0; hp1_arid<=0; hp1_arlen<=4'd15;
            hp0_awvalid<=0; hp0_awaddr<=0; hp0_wvalid<=0; hp0_wdata<=0;
            busy<=0; done<=0; err<=0; core_rst<=0;
            beats_issued<=0; imgs_done<=0; cyc<=0;
            ar_inf<=0; b_out<=0; dm_hi<=0; dm_pend<=0; img_ready<=0; x_wr_w<=0;
            x_dm_we<=0; x_dm_addr<=0; x_dm_wd<=0;
            ph<=PH_IDLE; next_ph<=PH_IDLE; t_idx<=0; grp<=0; kt<=0; gap<=0;
            sm_i<=0; kst_i<=0; kst_g<=0; xpr_i<=0; xpr_v<=0;
            k_we<=0; v_we<=0; wb_aw_pend<=0; wb_w_pend<=0;
            div_busy<=0; div_s<=0; div_b<=0; div_num<=0; div_quo<=0; div_rem<=0;
            kt_d1<=0; v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            p_d1<=0; p_d2<=0; p_d3<=0; p_d4<=0; p_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            t_d1<=0; t_d2<=0; t_d3<=0; t_d4<=0; t_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_v<=0; arg_i<=0; max_logit<=0; pred_cls<=0;
            for (i=0; i<10; i=i+1) cls_logits[i]<=0;
            for (i=0; i<16; i=i+1) begin acc[i]<=0; s_row[i]<=0; e_row[i]<=0; k_tmp[i]<=0; v_wdata[i]<=0; end
            for (i=0; i<32; i=i+1) ym_sum[i]<=0;
            for (i=0; i<8; i=i+1)  begin q_sm[i]<=0; c_sm[i]<=0; ym_sm[i]<=0; xp_row[i]<=0; end
            for (i=0; i<4; i=i+1)  p_sm[i]<=0;
        end else begin
            core_rst <= 1'b0;
            k_we     <= 1'b0;
            v_we     <= 1'b0;
            x_dm_we  <= 1'b0;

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

                // DMA load 1 image (64 beats = 128 x 32b words); pos_rd is already latched for x_wr_w
                if (rx1) begin
                    if (hp1_rresp != 2'b00) err <= 1'b1;
                    x_dm_we   <= 1'b1;
                    x_dm_addr <= x_wr_w;
                    x_dm_wd   <= hp1_rdata[31:0];
                    x_wr_w    <= x_wr_w + 7'd1;
                    dm_hi     <= hp1_rdata[63:32];
                    dm_pend   <= 1'b1;
                end else if (dm_pend) begin
                    x_dm_we   <= 1'b1;
                    x_dm_addr <= x_wr_w;
                    x_dm_wd   <= dm_hi;
                    dm_pend   <= 1'b0;
                    if (x_wr_w == 7'd127) begin
                        x_wr_w    <= 7'd0;
                        img_ready <= 1'b1;
                    end else begin
                        x_wr_w <= x_wr_w + 7'd1;
                    end
                end

                // Latch kt_d1 for x_word mux (aligned 1-cycle with wrd/krd/vrd/xp_rd)
                kt_d1 <= kt;

                v_d1 <= 1'b0;
                case (ph)
                    PH_IDLE: if (img_ready && (imgs_done < n_imgs)) begin
                        for (i=0; i<32; i=i+1) ym_sum[i] <= 11'd0;
                        t_idx <= 4'd0; grp <= 2'd0; kt <= 3'd0;
                        ph <= PH_K;
                    end

                    // Pass 1a: K[t, 0..31] for t=0..15 -> stored into k_bram[t][0..7]
                    PH_K: begin
                        v_d1<=1; p_d1<=PH_K; g_d1<=grp; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0;
                            gap <= 4'd7; next_ph <= PH_KST; ph <= PH_WAIT;
                        end else kt <= kt + 3'd1;
                    end
                    PH_KST: begin
                        // Write 4 x 32b SM8 words into k_bram[t_idx][{kst_g, kst_i}]
                        k_we    <= 1'b1;
                        k_wlane <= t_idx;
                        k_waddr <= {kst_g, kst_i};
                        k_wdata <= {
                            tc_to_sm8(clip_i7_24(k_tmp[{kst_i, 2'd3}], sh_k)),
                            tc_to_sm8(clip_i7_24(k_tmp[{kst_i, 2'd2}], sh_k)),
                            tc_to_sm8(clip_i7_24(k_tmp[{kst_i, 2'd1}], sh_k)),
                            tc_to_sm8(clip_i7_24(k_tmp[{kst_i, 2'd0}], sh_k))
                        };
                        if (kst_i == 2'd3) begin
                            kst_i <= 2'd0;
                            if (grp == 2'd1) begin
                                grp <= 2'd0;
                                if (t_idx == 4'd15) begin t_idx <= 4'd0; ph <= PH_V; end
                                else begin t_idx <= t_idx + 4'd1; ph <= PH_K; end
                            end else begin
                                grp <= grp + 2'd1;
                                ph  <= PH_K;
                            end
                        end else kst_i <= kst_i + 2'd1;
                    end

                    // Pass 1b: V[t, 0..31] for t=0..15 -> transposed into v_bram[d][{g, t[3:2]}] byte t[1:0]
                    PH_V: begin
                        v_d1<=1; p_d1<=PH_V; g_d1<=grp; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0;
                            if (grp == 2'd1) begin
                                grp <= 2'd0;
                                if (t_idx == 4'd15) begin
                                    t_idx <= 4'd0;
                                    xpr_i <= 3'd0; xpr_v <= 2'd0;
                                    gap <= 4'd7; next_ph <= PH_XP_RD; ph <= PH_WAIT;
                                end else t_idx <= t_idx + 4'd1;
                            end else grp <= grp + 2'd1;
                        end else kt <= kt + 3'd1;
                    end

                    // Buffer Xp[t] (8 x 32b words) for residual add in PH_O (1-cycle BRAM read lag)
                    PH_XP_RD: begin
                        if (xpr_v == 2'd2) xp_row[xpr_i - 3'd1] <= xp_rd;
                        else if (xpr_v == 2'd1) xp_row[7] <= xp_rd;
                        if (xpr_v == 2'd1) begin
                            xpr_i <= 3'd0; xpr_v <= 2'd0;
                            grp <= 2'd0; kt <= 3'd0;
                            ph <= PH_Q;
                        end else if (xpr_i == 3'd7) begin
                            xpr_v <= 2'd1;
                        end else begin
                            xpr_i <= xpr_i + 3'd1;
                            xpr_v <= 2'd2;
                        end
                    end

                    // Pass 2a: Q[t, 0..31]
                    PH_Q: begin
                        v_d1<=1; p_d1<=PH_Q; g_d1<=grp; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0;
                            if (grp == 2'd1) begin grp<=0; gap<=4'd7; next_ph<=PH_SCORE; ph<=PH_WAIT; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 3'd1;
                    end

                    // Pass 2b: S[t, 0..15] = Q[t] . K[0..15]^T >>> sh_s
                    PH_SCORE: begin
                        v_d1<=1; p_d1<=PH_SCORE; g_d1<=0; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0; sm_i <= 4'd0;
                            gap <= 4'd7; next_ph <= PH_SM_MAX; ph <= PH_WAIT;
                        end else kt <= kt + 3'd1;
                    end

                    // Row max over S[t, 0..15]
                    PH_SM_MAX: begin
                        if (sm_i == 4'd0) s_max <= s_row[0];
                        else if (s_row[sm_i] > s_max) s_max <= s_row[sm_i];
                        if (sm_i == 4'd15) begin sm_i <= 4'd0; e_sum <= 12'd0; ph <= PH_SM_EXP; end
                        else sm_i <= sm_i + 4'd1;
                    end

                    // exp_lut[clip(s_max - s_row[s], 0, 255)] + sum
                    PH_SM_EXP: begin : b_sm_exp
                        reg signed [23:0] d_s;
                        reg [7:0] lut_v;
                        d_s = s_max - s_row[sm_i];
                        if (d_s[23])           lut_v = exp_lut[0];
                        else if (|d_s[23:8])   lut_v = exp_lut[255];
                        else                   lut_v = exp_lut[d_s[7:0]];
                        e_row[sm_i] <= lut_v;
                        e_sum <= e_sum + {4'd0, lut_v};
                        if (sm_i == 4'd15) begin
                            div_s <= 4'd0; div_busy <= 1'b0;
                            ph <= PH_SM_DIV;
                        end else sm_i <= sm_i + 4'd1;
                    end

                    // Exact integer division: P[s] = (E[s] * 127) / max(1, e_sum)
                    PH_SM_DIV: begin
                        if (!div_busy) begin
                            div_num  <= ({6'd0, e_row[div_s]} << 7) - {6'd0, e_row[div_s]}; // E[s] * 127
                            div_quo  <= 14'd0;
                            div_rem  <= 13'd0;
                            div_b    <= 4'd13;
                            div_busy <= 1'b1;
                        end else begin
                            if (div_ge) begin
                                div_rem <= div_rem_next[12:0] - {1'b0, e_sum};
                                div_quo <= {div_quo[12:0], 1'b1};
                            end else begin
                                div_rem <= div_rem_next[12:0];
                                div_quo <= {div_quo[12:0], 1'b0};
                            end
                            div_num <= {div_num[12:0], 1'b0};
                            if (div_b == 4'd0) begin
                                div_busy <= 1'b0;
                                case (div_s[1:0])
                                    2'd0: p_sm[div_s[3:2]][7:0]   <= div_ge ? {div_quo[6:0], 1'b1} : {div_quo[6:0], 1'b0};
                                    2'd1: p_sm[div_s[3:2]][15:8]  <= div_ge ? {div_quo[6:0], 1'b1} : {div_quo[6:0], 1'b0};
                                    2'd2: p_sm[div_s[3:2]][23:16] <= div_ge ? {div_quo[6:0], 1'b1} : {div_quo[6:0], 1'b0};
                                    2'd3: p_sm[div_s[3:2]][31:24] <= div_ge ? {div_quo[6:0], 1'b1} : {div_quo[6:0], 1'b0};
                                endcase
                                if (div_s == 4'd15) begin
                                    div_s <= 4'd0; grp <= 2'd0; kt <= 3'd0;
                                    ph <= PH_CTX;
                                end else div_s <= div_s + 4'd1;
                            end else div_b <= div_b - 4'd1;
                        end
                    end

                    // Pass 2c: C[t, 0..31] = (P[t] . V) >>> 7
                    PH_CTX: begin
                        v_d1<=1; p_d1<=PH_CTX; g_d1<=grp; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd3) begin
                            kt <= 3'd0;
                            if (grp == 2'd1) begin grp<=0; gap<=4'd7; next_ph<=PH_O; ph<=PH_WAIT; end
                            else grp <= grp + 2'd1;
                        end else kt <= kt + 3'd1;
                    end

                    // Pass 2d: Y[t, 0..31] = clip_u7(ReLU((C[t] @ Wo^T >>> sh_o) + (Xp[t] >>> sh_res)))
                    PH_O: begin
                        v_d1<=1; p_d1<=PH_O; g_d1<=grp; t_d1<=t_idx; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0;
                            if (grp == 2'd1) begin
                                grp <= 2'd0;
                                if (t_idx == 4'd15) begin
                                    t_idx <= 4'd0;
                                    gap <= 4'd7; next_ph <= PH_CLS; ph <= PH_WAIT;
                                end else begin
                                    t_idx <= t_idx + 4'd1;
                                    xpr_i <= 3'd0; xpr_v <= 2'd0;
                                    gap <= 4'd7; next_ph <= PH_XP_RD; ph <= PH_WAIT;
                                end
                            end else grp <= grp + 2'd1;
                        end else kt <= kt + 3'd1;
                    end

                    // Pass 3: CLS head logits = Ym @ Wc^T + ibc
                    PH_CLS: begin
                        v_d1<=1; p_d1<=PH_CLS; g_d1<=0; t_d1<=0; e_d1<=is_last_kt;
                        if (kt == 3'd7) begin
                            kt <= 3'd0; arg_i <= 4'd0;
                            gap <= 4'd7; next_ph <= PH_ARG; ph <= PH_WAIT;
                        end else kt <= kt + 3'd1;
                    end

                    // Serial 10-cycle argmax (breaks 9-deep 24b combinational compare chain!)
                    PH_ARG: begin
                        if (arg_i == 4'd0) begin
                            max_logit <= cls_logits[0];
                            pred_cls  <= 4'd0;
                        end else if (cls_logits[arg_i] > max_logit) begin
                            max_logit <= cls_logits[arg_i];
                            pred_cls  <= arg_i;
                        end
                        if (arg_i == 4'd9) begin
                            arg_i <= 4'd0;
                            ph    <= PH_OUT;
                        end else arg_i <= arg_i + 4'd1;
                    end

                    PH_OUT: begin
                        if (aw_fire) begin hp0_awvalid<=0; wb_aw_pend<=0; end
                        if (w_fire)  begin hp0_wvalid<=0;  wb_w_pend<=0;  end
                        if (!wb_aw_pend && !wb_w_pend) begin
                            hp0_wdata   <= {max_logit, 8'd0, 20'd0, pred_cls};
                            hp0_awaddr  <= hp0_awaddr + ((imgs_done == 32'd0) ? 32'd0 : 32'd8);
                            hp0_awvalid <= 1'b1; hp0_wvalid <= 1'b1;
                            wb_aw_pend  <= 1'b1; wb_w_pend  <= 1'b1;
                            imgs_done   <= imgs_done + 32'd1;
                            img_ready   <= 1'b0;
                            ph          <= PH_IDLE;
                        end
                    end

                    PH_WAIT: begin
                        if (gap == 4'd0) begin
                            if (next_ph == PH_CLS) begin
                                for (i=0; i<8; i=i+1) begin
                                    ym_sm[i] <= {
                                        1'b0, ym_sum[i*4+3][10:4],
                                        1'b0, ym_sum[i*4+2][10:4],
                                        1'b0, ym_sum[i*4+1][10:4],
                                        1'b0, ym_sum[i*4+0][10:4]
                                    };
                                end
                            end
                            ph <= next_ph;
                        end else gap <= gap - 4'd1;
                    end

                    default: ph <= PH_IDLE;
                endcase

                if (ph != PH_OUT) begin
                    if (aw_fire) begin hp0_awvalid<=0; wb_aw_pend<=0; end
                    if (w_fire)  begin hp0_wvalid<=0;  wb_w_pend<=0;  end
                end

                // Pipeline align registers
                v_d2<=v_d1; p_d2<=p_d1; g_d2<=g_d1; t_d2<=t_d1; e_d2<=e_d1;
                v_d3<=v_d2; p_d3<=p_d2; g_d3<=g_d2; t_d3<=t_d2; e_d3<=e_d2;
                v_d4<=v_d3; p_d4<=p_d3; g_d4<=g_d3; t_d4<=t_d3; e_d4<=e_d3;
                v_d5<=v_d4; p_d5<=p_d4; g_d5<=g_d4; t_d5<=t_d4; e_d5<=e_d4;

                pq_v <= 1'b0;
                if (v_d5) begin
                    if (e_d5) begin
                        for (i=0; i<16; i=i+1) begin
                            pq_val[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]})
                                         + ((p_d5 == PH_CLS && i < 10) ? b_mem[i] : 24'sd0);
                            acc[i]    <= 24'sd0;
                        end
                        pq_v <= 1'b1; pq_p <= p_d5; pq_g <= g_d5; pq_t <= t_d5;
                    end else begin
                        for (i=0; i<16; i=i+1)
                            acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
                    end
                end

                if (pq_v) begin
                    case (pq_p)
                        PH_K: begin
                            for (i=0; i<16; i=i+1) k_tmp[i] <= pq_val[i];
                            kst_i <= 2'd0;
                            kst_g <= pq_g[0];
                        end
                        PH_V: begin
                            v_we    <= 1'b1;
                            v_waddr <= {pq_g[0], pq_t[3:2]};
                            v_wbyte <= pq_t[1:0];
                            for (i=0; i<16; i=i+1)
                                v_wdata[i] <= tc_to_sm8(clip_i7_24(pq_val[i], sh_v));
                        end
                        PH_Q: begin
                            for (i=0; i<4; i=i+1)
                                q_sm[{pq_g[0], i[1:0]}] <= {
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+3], sh_q)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+2], sh_q)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+1], sh_q)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+0], sh_q))
                                };
                        end
                        PH_SCORE: begin
                            for (i=0; i<16; i=i+1)
                                s_row[i] <= pq_val[i] >>> sh_s;
                        end
                        PH_CTX: begin
                            for (i=0; i<4; i=i+1)
                                c_sm[{pq_g[0], i[1:0]}] <= {
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+3], 4'd7)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+2], 4'd7)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+1], 4'd7)),
                                    tc_to_sm8(clip_i7_24(pq_val[i*4+0], 4'd7))
                                };
                        end
                        PH_O: begin : b_o_wr
                            reg [7:0] yv;
                            reg signed [7:0] xpv;
                            for (i=0; i<16; i=i+1) begin
                                case (i[1:0])
                                    2'd0: xpv = xp_row[{pq_g[0], i[3:2]}][7:0];
                                    2'd1: xpv = xp_row[{pq_g[0], i[3:2]}][15:8];
                                    2'd2: xpv = xp_row[{pq_g[0], i[3:2]}][23:16];
                                    2'd3: xpv = xp_row[{pq_g[0], i[3:2]}][31:24];
                                endcase
                                yv = clip_u7_res(pq_val[i], sh_o, xpv, sh_res);
                                ym_sum[{pq_g[0], i[3:0]}] <= ym_sum[{pq_g[0], i[3:0]}] + {3'd0, yv};
                            end
                        end
                        PH_CLS: begin
                            for (i=0; i<10; i=i+1)
                                cls_logits[i] <= pq_val[i];
                        end
                        default: ;
                    endcase
                end

                if (imgs_done >= n_imgs && !wb_aw_pend && !wb_w_pend && b_out == 5'd0 && ph == PH_IDLE) begin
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
                        8'h1C: n_imgs      <= wdata_r;
                        8'h20: total_beats <= wdata_r;
                        8'h24: w_slot      <= wdata_r[6:0];
                        8'h2C: begin
                            sh_q   <= wdata_r[3:0];
                            sh_k   <= wdata_r[7:4];
                            sh_v   <= wdata_r[11:8];
                            sh_s   <= wdata_r[15:12];
                            sh_o   <= wdata_r[19:16];
                            sh_res <= wdata_r[23:20];
                        end
                        8'h30: bias_idx <= wdata_r[3:0];
                        8'h34: begin
                            if (bias_idx < 4'd10) b_mem[bias_idx] <= wdata_r[23:0];
                            bias_idx <= bias_idx + 4'd1;
                        end
                        8'h38: lut_idx <= wdata_r[7:0];
                        8'h3C: begin
                            exp_lut[lut_idx] <= wdata_r[7:0];
                            lut_idx <= lut_idx + 8'd1;
                        end
                        8'h40: pos_idx <= wdata_r[6:0];
                        8'h44: pos_idx <= pos_idx + 7'd1;
                        8'h0C: if (wdata_r[0]) begin
                            busy<=1; done<=0; err<=0; core_rst<=1;
                            hp1_araddr<=x_base; hp1_arid<=0;
                            hp1_arlen <= (total_beats > 32'd16) ? 4'd15 : (total_beats[3:0] - 4'd1);
                            hp1_arvalid <= (total_beats != 32'd0);
                            beats_issued <= total_beats;
                            hp0_awaddr<=y_base; hp0_awvalid<=0; hp0_wvalid<=0;
                            imgs_done<=0; cyc<=0; ar_inf<=0; b_out<=0;
                            dm_pend<=0; img_ready<=0; x_wr_w<=0; x_dm_we<=0;
                            ph<=PH_IDLE; next_ph<=PH_IDLE; t_idx<=0; grp<=0; kt<=0; gap<=0;
                            sm_i<=0; kst_i<=0; kst_g<=0; xpr_i<=0; xpr_v<=0; arg_i<=0;
                            wb_aw_pend<=0; wb_w_pend<=0; div_busy<=0;
                            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0; pq_v<=0;
                            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
                            for (i=0; i<32; i=i+1) ym_sum[i] <= 11'd0;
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
                    8'h00: gp0_rdata <= 32'hEBA2_00CD;
                    8'h10: gp0_rdata <= {29'd0, err, done, busy};
                    8'h14: gp0_rdata <= cyc;
                    8'h18: gp0_rdata <= imgs_done;
                    8'h1C: gp0_rdata <= n_imgs;
                    default: gp0_rdata <= 32'd0;
                endcase
                gp0_arready<=0; gp0_rvalid<=1;
            end
            if (gp0_rvalid && gp0_rready) begin gp0_rvalid<=0; gp0_arready<=1; end
        end
    end
endmodule
`default_nettype wire
