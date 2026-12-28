`default_nettype none
// Zero-DSP exact FP4 (E2M1) x FP4 (E2M1) multiplier!
// Output p_q42 is signed 9-bit integer in [-144, +144] representing (a * b) * 4.
// Since E2M1 has only 16 values, a*b is exact with ZERO rounding and maps to tiny LUT6s!
module fp4_e2m1_mul (
    input  wire [3:0]        a,
    input  wire [3:0]        b,
    output wire signed [8:0] p_q42
);
    // Exact magnitude x2 lookup: {0, 1, 2, 3, 4, 6, 8, 12} (4-bit unsigned)
    reg [3:0] ma, mb;
    always @(*) begin
        case (a[2:0])
            3'd0: ma = 4'd0;
            3'd1: ma = 4'd1;
            3'd2: ma = 4'd2;
            3'd3: ma = 4'd3;
            3'd4: ma = 4'd4;
            3'd5: ma = 4'd6;
            3'd6: ma = 4'd8;
            3'd7: ma = 4'd12;
        endcase
        case (b[2:0])
            3'd0: mb = 4'd0;
            3'd1: mb = 4'd1;
            3'd2: mb = 4'd2;
            3'd3: mb = 4'd3;
            3'd4: mb = 4'd4;
            3'd5: mb = 4'd6;
            3'd6: mb = 4'd8;
            3'd7: mb = 4'd12;
        endcase
    end

    wire [7:0] prod = ma * mb; // max 12*12 = 144 (fits in 8-bit unsigned!)
    wire       sgn  = a[3] ^ b[3];
    assign p_q42 = sgn ? -$signed({1'b0, prod}) : $signed({1'b0, prod});
endmodule
`default_nettype wire
