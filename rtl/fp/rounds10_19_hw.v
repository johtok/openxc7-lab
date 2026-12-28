`default_nettype none
// Round 19 Hardware Primitives for OpenXC7 / XC7Z010CLG400-1

// Hard-sigmoid (clip(0.25*x + 0.5, 0, 1)) — zero DSPs, zero ROM!
module hard_sigmoid_q44 (
    input  wire signed [7:0] x_q44,
    output wire [7:0]        y_q08
);
    wire signed [8:0] shifted = (x_q44 <<< 2) + 9'sd128; // 0.25*x + 0.5 in Q0.8
    assign y_q08 = (shifted <= 9'sd0) ? 8'd0 : (shifted >= 9'sd255) ? 8'd255 : shifted[7:0];
endmodule

// Power-of-2 multiplier (shift-only, zero DSP48E1!)
module pot_mul_shift (
    input  wire signed [15:0] x,
    input  wire [2:0]         shamt,
    input  wire               neg,
    output wire signed [15:0] y
);
    wire signed [15:0] mag = x >>> shamt;
    assign y = neg ? -mag : mag;
endmodule

// RNS channel accumulator mod 255 (exact end-around carry: 256 == 1 mod 255!)
module rns_add_mod255 (
    input  wire [7:0] a,
    input  wire [7:0] b,
    output wire [7:0] y
);
    wire [8:0] s = {1'b0, a} + {1'b0, b};
    wire [7:0] folded = s[7:0] + {7'd0, s[8]};
    assign y = (folded == 8'hFF) ? 8'd0 : folded;
endmodule

// BF16 Kahan-compensated 16-bit integer accumulator step
module kahan_acc_16 (
    input  wire        clk,
    input  wire signed [15:0] dx,
    output reg  signed [15:0] sum = 16'sd0,
    output reg  signed [15:0] comp = 16'sd0
);
    wire signed [15:0] y = dx - comp;
    wire signed [15:0] t = sum + y;
    always @(posedge clk) begin
        comp <= (t - sum) - y;
        sum  <= t;
    end
endmodule
`default_nettype wire
