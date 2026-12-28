`default_nettype none
module mac_int8_1 (
    input  wire        clk,
    input  wire        rst,
    input  wire        en,
    input  wire signed [7:0]  a,
    input  wire signed [7:0]  b,
    output reg  signed [31:0] acc
);
    reg signed [7:0]  a_r, b_r;
    reg signed [15:0] prod_r;

    always @(posedge clk) begin
        if (rst) begin
            a_r    <= 8'sd0;
            b_r    <= 8'sd0;
            prod_r <= 16'sd0;
            acc    <= 32'sd0;
        end else if (en) begin
            a_r    <= a;
            b_r    <= b;
            prod_r <= a_r * b_r;
            acc    <= acc + {{16{prod_r[15]}}, prod_r};
        end
    end
endmodule
`default_nettype wire
