`default_nettype none
// Unmodified, pragma-free UINT2 broadcast array:
//   80 triple-PE groups (8 rows x 10 cols x 3 lanes) = 240 logical UINT2 MACs/cycle!
//   With pack_u2_mac.so: packs 80/80 triples into 80/80 DSP48E1 (100% DSP utilization)
//   in P <= P + M mode (k=10, exact for up to 113 consecutive accumulations per lane).
//   At 100 MHz -> 24 GMAC/s (48 GOP/s)
//   At 200 MHz -> 48 GMAC/s (96 GOP/s)
module sys_u2_240mac_bcast (
    input  wire         clk,
    input  wire         rst,
    input  wire         en,
    input  wire [479:0] a_flat,
    input  wire [159:0] b_flat,
    output wire         obs
);
    localparam integer GROUPS = 80;
    wire [GROUPS-1:0] grp_red;

    genvar g;
    generate
        for (g = 0; g < GROUPS; g = g + 1) begin : g_grp
            wire [1:0] a0 = a_flat[6*g + 0 +: 2];
            wire [1:0] a1 = a_flat[6*g + 2 +: 2];
            wire [1:0] a2 = a_flat[6*g + 4 +: 2];
            wire [1:0] b  = b_flat[2*g + 0 +: 2];
            reg  [9:0] acc0, acc1, acc2;

            always @(posedge clk) begin
                if (rst) begin
                    acc0 <= 10'd0;
                    acc1 <= 10'd0;
                    acc2 <= 10'd0;
                end else if (en) begin
                    acc0 <= acc0 + (a0 * b);
                    acc1 <= acc1 + (a1 * b);
                    acc2 <= acc2 + (a2 * b);
                end
            end

            assign grp_red[g] = (^acc0) ^ (^acc1) ^ (^acc2);
        end
    endgenerate

    assign obs = ^grp_red;
endmodule

module wrap_sys_u2_240mac_bcast (input wire clk, rst, en, output wire obs);
    // 4 independent 32-bit LFSRs (128 uncorrelated pseudo-random bits rotated per slice)
    wire [31:0] r0, r1, r2, r3;
    lfsr32 #(.SEED(32'h1357_9BDF), .POLY(32'h8020_0003)) l0 (.clk(clk), .rst(rst), .en(en), .q(r0));
    lfsr32 #(.SEED(32'h2468_ACE0), .POLY(32'h8000_0057)) l1 (.clk(clk), .rst(rst), .en(en), .q(r1));
    lfsr32 #(.SEED(32'hCAFE_BABE), .POLY(32'h8000_0062)) l2 (.clk(clk), .rst(rst), .en(en), .q(r2));
    lfsr32 #(.SEED(32'hDEAD_C0DE), .POLY(32'h8000_0EA6)) l3 (.clk(clk), .rst(rst), .en(en), .q(r3));

    // Provide distinct 2-bit inputs across all 80 groups without duplicating exact signals
    wire [127:0] pool = {r3, r2, r1, r0};
    wire [479:0] a_flat;
    wire [159:0] b_flat;
    genvar i;
    generate
        for (i = 0; i < 80; i = i + 1) begin : g_feed
            assign a_flat[6*i + 0 +: 2] = {pool[(2*i +  1) % 128] ^ pool[(3*i + 18) % 128], pool[(2*i +  0) % 128] ^ pool[(3*i + 17) % 128]};
            assign a_flat[6*i + 2 +: 2] = {pool[(2*i + 32) % 128] ^ pool[(5*i + 12) % 128], pool[(2*i + 31) % 128] ^ pool[(5*i + 11) % 128]};
            assign a_flat[6*i + 4 +: 2] = {pool[(2*i + 64) % 128] ^ pool[(7*i +  6) % 128], pool[(2*i + 63) % 128] ^ pool[(7*i +  5) % 128]};
            assign b_flat[2*i + 0 +: 2] = {pool[(2*i + 98) % 128], pool[(2*i + 97) % 128]};
        end
    endgenerate

    sys_u2_240mac_bcast u (
        .clk(clk), .rst(rst), .en(en),
        .a_flat(a_flat), .b_flat(b_flat),
        .obs(obs)
    );
endmodule
`default_nettype wire
