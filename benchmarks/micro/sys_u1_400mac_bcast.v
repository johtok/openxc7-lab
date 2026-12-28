`default_nettype none
// Unmodified, pragma-free 400-MAC/cycle UINT1 array (80 groups x 5 lanes):
//   Discovered by optimizer/synthesize_dsp_layout.py (Z3-proven UNSAT, 6.3 ms!):
//     5 lanes x k=5 (A[21:0], A[24]==0, T_max=31) -> 80/80 DSP48E1 (100% DSPs)!
//   At 100 MHz -> 40 GMAC/s (80 GOP/s)
//   At 200 MHz -> 80 GMAC/s (160 GOP/s)
module sys_u1_400mac_bcast (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire [399:0] a_flat,
    input  wire [79:0]  b_flat,
    output wire         obs
);
    localparam integer GROUPS = 80;
    wire [GROUPS-1:0] grp_red;

    genvar g;
    generate
        for (g = 0; g < GROUPS; g = g + 1) begin : g_grp
            wire a0 = a_flat[5*g + 0];
            wire a1 = a_flat[5*g + 1];
            wire a2 = a_flat[5*g + 2];
            wire a3 = a_flat[5*g + 3];
            wire a4 = a_flat[5*g + 4];
            wire b  = b_flat[g];
            reg  [4:0] acc0, acc1, acc2, acc3, acc4;

            always @(posedge clk) begin
                if (rst) begin
                    acc0 <= 5'd0; acc1 <= 5'd0; acc2 <= 5'd0; acc3 <= 5'd0; acc4 <= 5'd0;
                end else if (en) begin
                    acc0 <= acc0 + (a0 * b);
                    acc1 <= acc1 + (a1 * b);
                    acc2 <= acc2 + (a2 * b);
                    acc3 <= acc3 + (a3 * b);
                    acc4 <= acc4 + (a4 * b);
                end
            end

            assign grp_red[g] = (^acc0) ^ (^acc1) ^ (^acc2) ^ (^acc3) ^ (^acc4);
        end
    endgenerate

    assign obs = ^grp_red;
endmodule

module wrap_sys_u1_400mac_bcast (input wire clk, rst, en, output wire obs);
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

    wire [127:0] pool = {r3, r2, r1, r0};
    wire [399:0] a_flat;
    wire [79:0]  b_flat;
    genvar i;
    generate
        for (i = 0; i < 80; i = i + 1) begin : g_feed
            assign a_flat[5*i + 0] = pool[(i +  0) % 128] ^ pool[(3*i + 17) % 128];
            assign a_flat[5*i + 1] = pool[(i + 23) % 128] ^ pool[(5*i + 11) % 128];
            assign a_flat[5*i + 2] = pool[(i + 47) % 128] ^ pool[(7*i +  5) % 128];
            assign a_flat[5*i + 3] = pool[(i + 71) % 128] ^ pool[(3*i + 53) % 128];
            assign a_flat[5*i + 4] = pool[(i + 97) % 128] ^ pool[(5*i + 61) % 128];
            assign b_flat[i]       = pool[(2*i + 13) % 128];
        end
    endgenerate

    sys_u1_400mac_bcast u (.clk(clk), .rst(rst), .en(en), .a_flat(a_flat), .b_flat(b_flat), .obs(obs));
endmodule
`default_nettype wire
