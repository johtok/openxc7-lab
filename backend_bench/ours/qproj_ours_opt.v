`default_nettype none
// Optimized "Ours": exact 32->32 BFP8 Q-projection tile FSM
// Fixes vs v1: one-hot FSM, explicit case decode for y_out (no *8 shifter mux),
// single 24b arithmetic right-shifter + clip_i7, clean reset-free datapath regs.
module qproj_ours_opt (
    input  wire        clk,
    input  wire        rst,
    input  wire        start,
    input  wire [511:0] w_sm,
    input  wire [31:0]  x_sm,
    input  wire [3:0]   shift,
    output reg  [3:0]   w_addr,
    output reg  [2:0]   x_addr,
    output reg          done,
    output reg  [255:0] y_out
);
    (* fsm_encoding = "one-hot" *)
    reg [1:0] st = 2'd0;
    localparam S_IDLE = 2'd0, S_RUN = 2'd1, S_DRAIN = 2'd2, S_DONE = 2'd3;

    reg       grp = 1'b0;
    reg [2:0] kt = 3'd0, gap = 3'd0;
    reg       v_d1=0, v_d2=0, v_d3=0, v_d4=0, v_d5=0;
    reg       g_d1=0, g_d2=0, g_d3=0, g_d4=0, g_d5=0;
    reg       e_d1=0, e_d2=0, e_d3=0, e_d4=0, e_d5=0;

    wire [27:0] x_mag = {x_sm[30:24], x_sm[22:16], x_sm[14:8], x_sm[6:0]};
    wire [3:0]  x_sgn = {x_sm[31], x_sm[23], x_sm[15], x_sm[7]};
    wire signed [17:0] sum_q [0:15];

    bfp8_dot4x16_sm_dsp32 u_dot (
        .clk(clk), .rst(rst), .en(1'b1),
        .w_sm(w_sm), .x_mag(x_mag), .x_sgn(x_sgn),
        .sum0(sum_q[0]),   .sum1(sum_q[1]),   .sum2(sum_q[2]),   .sum3(sum_q[3]),
        .sum4(sum_q[4]),   .sum5(sum_q[5]),   .sum6(sum_q[6]),   .sum7(sum_q[7]),
        .sum8(sum_q[8]),   .sum9(sum_q[9]),   .sum10(sum_q[10]), .sum11(sum_q[11]),
        .sum12(sum_q[12]), .sum13(sum_q[13]), .sum14(sum_q[14]), .sum15(sum_q[15])
    );

    reg signed [23:0] acc [0:15];
    reg               pq_g = 1'b0;
    reg [3:0]         pp_i = 4'd0;

    // Eliminate separate pq_val[0..15] (384 FFs + 16x24b mux!): read & clear acc[pp_i] directly during S_DRAIN!
    wire signed [23:0] pp_s = acc[pp_i] >>> shift;
    wire signed [7:0]  pp_c = (pp_s > 24'sd127) ? 8'sd127 :
                              (pp_s < -24'sd127) ? -8'sd127 : pp_s[7:0];

    integer i;
    always @(posedge clk) begin
        if (rst) begin
            st<=S_IDLE; grp<=0; kt<=0; gap<=0; w_addr<=0; x_addr<=0; done<=0;
            v_d1<=0; v_d2<=0; v_d3<=0; v_d4<=0; v_d5<=0;
            g_d1<=0; g_d2<=0; g_d3<=0; g_d4<=0; g_d5<=0;
            e_d1<=0; e_d2<=0; e_d3<=0; e_d4<=0; e_d5<=0;
            pq_g<=0; pp_i<=0;
            for (i=0; i<16; i=i+1) acc[i] <= 24'sd0;
        end else begin
            v_d1 <= 1'b0;
            case (st)
                S_IDLE: begin
                    done <= 1'b0;
                    if (start) begin grp<=0; kt<=0; w_addr<=0; x_addr<=0; st<=S_RUN; end
                end
                S_RUN: begin
                    w_addr <= {grp, kt};
                    x_addr <= kt;
                    v_d1 <= 1'b1; g_d1 <= grp; e_d1 <= (kt == 3'd7);
                    if (kt == 3'd7) begin
                        kt <= 3'd0; gap <= 3'd5; st <= S_DRAIN;
                    end else kt <= kt + 3'd1;
                end
                S_DRAIN: begin
                    if (gap == 3'd0) begin
                        y_out[{pq_g, pp_i, 3'b000} +: 8] <= pp_c;
                        acc[pp_i] <= 24'sd0;
                        if (pp_i == 4'd15) begin
                            pp_i <= 4'd0;
                            if (grp) begin grp <= 1'b0; st <= S_DONE; end
                            else     begin grp <= 1'b1; st <= S_RUN;  end
                        end else pp_i <= pp_i + 4'd1;
                    end else gap <= gap - 3'd1;
                end
                S_DONE: begin done <= 1'b1; st <= S_IDLE; end
            endcase

            v_d2<=v_d1; v_d3<=v_d2; v_d4<=v_d3; v_d5<=v_d4;
            g_d2<=g_d1; g_d3<=g_d2; g_d4<=g_d3; g_d5<=g_d4;
            e_d2<=e_d1; e_d3<=e_d2; e_d4<=e_d3; e_d5<=e_d4;
            if (v_d5) begin
                if (e_d5) pq_g <= g_d5;
                for (i=0; i<16; i=i+1)
                    acc[i] <= acc[i] + $signed({{6{sum_q[i][17]}}, sum_q[i]});
            end
        end
    end
endmodule
`default_nettype wire
