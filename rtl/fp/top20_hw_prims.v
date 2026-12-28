`default_nettype none
// Round 9 Top-20 EXACT Hardware Primitives for OpenXC7 / XC7Z010CLG400-1

// #41: DSP48E1 pre-adder (A + D) * B -> 2-tap symmetric FIR in 1 DSP48E1 (vs 2!)
module dsp_preadder_sym2 (
    input  wire        clk,
    input  wire signed [15:0] a, d, b,
    output reg  signed [32:0] p = 33'sd0
);
    (* use_dsp = "yes" *) reg signed [16:0] ad = 17'sd0;
    always @(posedge clk) begin
        ad <= a + d;
        p  <= ad * b;
    end
endmodule

// #49: Pipelined 3-input ternary adder (a + b + c) using minimal LUT6+CARRY4
module ternary_add_16 (
    input  wire        clk,
    input  wire [15:0] a, b, c,
    output reg  [17:0] s = 18'd0
);
    always @(posedge clk) s <= a + b + c;
endmodule

// #6: SRL32E shift-register line buffer (replaces FFs with LUTRAM shift regs!)
module conv_linebuf_32 (
    input  wire       clk,
    input  wire [7:0] din,
    output wire [7:0] dout
);
    reg [7:0] sr [0:31];
    integer i;
    always @(posedge clk) begin
        sr[0] <= din;
        for (i = 1; i < 32; i = i + 1) sr[i] <= sr[i - 1];
    end
    assign dout = sr[31];
endmodule

// #50: Reset-free streaming MAC (eliminates global rst fanout tree!)
module mac_no_rst (
    input  wire        clk,
    input  wire signed [7:0] a, b,
    output reg  signed [23:0] acc = 24'sd0
);
    always @(posedge clk) acc <= acc + a * b;
endmodule
`default_nettype wire
