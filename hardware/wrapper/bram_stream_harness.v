`default_nettype none
// BRAM-backed streaming register harness (PS7 M_AXI_GP0-ready interface!).
// Provides a consistent register map across all hardware ML benchmarks:
//   0x00  Design ID       (RO: 32'hEBA2_0010)
//   0x04  Interface Ver   (RO: 32'h0001_0000)
//   0x08  Control         (WO: bit0=start, bit1=rst)
//   0x0C  Status          (RO: bit0=busy, bit1=done)
//   0x10  Cycle Count Lo  (RO)
//   0x14  Cycle Count Hi  (RO)
//   0x18  Input BRAM Data (WO: auto-increments write pointer)
//   0x1C  Output Checksum (RO: XOR/rotate signature of processed stream)
module bram_stream_harness #(
    parameter integer DEPTH = 256,
    parameter integer ADDR_W = $clog2(DEPTH),
    parameter [31:0] DESIGN_ID = 32'hEBA2_0010
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        wr_en,
    input  wire [7:0]  addr,
    input  wire [31:0] wdata,
    output reg  [31:0] rdata
);
    reg [31:0] mem [0:DEPTH-1];
    reg [ADDR_W-1:0] wr_ptr = 0;
    reg [ADDR_W-1:0] rd_ptr = 0;
    reg [31:0]       mem_q = 32'd0;
    reg [63:0] cyc = 64'd0;
    reg [31:0] checksum = 32'd0;
    reg        busy = 1'b0;
    reg        done = 1'b0;

    always @(posedge clk) begin
        mem_q <= mem[rd_ptr];
        if (!rst_n) begin
            wr_ptr <= 0; rd_ptr <= 0;
            cyc <= 64'd0; checksum <= 32'd0;
            busy <= 1'b0; done <= 1'b0; rdata <= 32'd0;
        end else begin
            // Write handler
            if (wr_en) begin
                case (addr)
                    8'h08: begin
                        if (wdata[1]) begin
                            wr_ptr <= 0; rd_ptr <= 0;
                            cyc <= 64'd0; checksum <= 32'd0;
                            busy <= 1'b0; done <= 1'b0;
                        end else if (wdata[0] && !busy) begin
                            busy <= 1'b1; done <= 1'b0;
                            rd_ptr <= 0; cyc <= 64'd0; checksum <= 32'd0;
                        end
                    end
                    8'h18: begin
                        mem[wr_ptr] <= wdata;
                        wr_ptr <= wr_ptr + 1'b1;
                    end
                    default: ;
                endcase
            end

            // Streaming engine (1 word/cycle out of synchronous BRAM)
            if (busy) begin
                cyc <= cyc + 64'd1;
                checksum <= {checksum[30:0], checksum[31]} ^ mem_q;
                if (rd_ptr == DEPTH - 1) begin
                    busy <= 1'b0;
                    done <= 1'b1;
                end else begin
                    rd_ptr <= rd_ptr + 1'b1;
                end
            end

            // Read mux
            case (addr)
                8'h00: rdata <= DESIGN_ID;
                8'h04: rdata <= 32'h0001_0000;
                8'h0C: rdata <= {30'd0, done, busy};
                8'h10: rdata <= cyc[31:0];
                8'h14: rdata <= cyc[63:32];
                8'h1C: rdata <= checksum;
                default: rdata <= 32'd0;
            endcase
        end
    end
endmodule
`default_nettype wire
