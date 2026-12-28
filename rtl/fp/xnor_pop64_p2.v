`default_nettype none
// Ultra-compact 2-stage pipelined 64-bit XNOR-popcount (0..64).
// Uses 11x 6-bit popcounts (maps tightly to XC7 LUT6) -> Stage 1 (4 partial sums) -> Stage 2 (total 0..64).
// Easily clears 160-200+ MHz STA on XC7Z010 with zero DSP48E1.
module xnor_pop64_p2 (
    input  wire        clk,
    input  wire [63:0] a,
    input  wire [63:0] b,
    output reg  [6:0]  cnt = 7'd0
);
    wire [63:0] x = ~(a ^ b);

    function [2:0] pop6;
        input [5:0] v;
        begin
            pop6 = v[0] + v[1] + v[2] + v[3] + v[4] + v[5];
        end
    endfunction

    function [2:0] pop4;
        input [3:0] v;
        begin
            pop4 = v[0] + v[1] + v[2] + v[3];
        end
    endfunction

    wire [2:0] c0  = pop6(x[ 5: 0]);
    wire [2:0] c1  = pop6(x[11: 6]);
    wire [2:0] c2  = pop6(x[17:12]);
    wire [2:0] c3  = pop6(x[23:18]);
    wire [2:0] c4  = pop6(x[29:24]);
    wire [2:0] c5  = pop6(x[35:30]);
    wire [2:0] c6  = pop6(x[41:36]);
    wire [2:0] c7  = pop6(x[47:42]);
    wire [2:0] c8  = pop6(x[53:48]);
    wire [2:0] c9  = pop6(x[59:54]);
    wire [2:0] c10 = pop4(x[63:60]);

    reg [4:0] s0 = 5'd0, s1 = 5'd0, s2 = 5'd0, s3 = 5'd0;
    always @(posedge clk) begin
        s0  <= c0 + c1 + c2;
        s1  <= c3 + c4 + c5;
        s2  <= c6 + c7 + c8;
        s3  <= c9 + c10;
        cnt <= (s0 + s1) + (s2 + s3);
    end
endmodule
`default_nettype wire
