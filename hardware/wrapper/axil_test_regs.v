`default_nettype none
// Minimal Zynq M_AXI_GP0 (AXI3 single-beat) slave implementing the OpenXC7 Lab
// common hardware test register map:
//   0x00  Design ID            (RO)
//   0x04  Interface version    (RO, 0x0001_0000)
//   0x08  Control              (RW, bit0=start self-clear, bit1=soft_rst self-clear)
//   0x0C  Status               (RO, bit0=busy, bit1=done, bit2=error)
//   0x10  Cycle counter low    (RO)
//   0x14  Cycle counter high   (RO)
//   0x18  Test seed            (RW)
//   0x1C  Error count          (RO)
//   0x20  Result checksum      (RO)
//   0x24  Work item count      (RW)
module axil_test_regs #(
    parameter [31:0] DESIGN_ID = 32'hEB42_0001,
    parameter [31:0] IF_VERSION = 32'h0001_0000,
    parameter [31:0] DEFAULT_ITEMS = 32'd1024
) (
    input  wire        aclk,
    input  wire        aresetn,

    // AXI3 Write Address
    input  wire [11:0] s_awid,
    input  wire [31:0] s_awaddr,
    input  wire        s_awvalid,
    output reg         s_awready = 1'b1,

    // AXI3 Write Data
    input  wire [31:0] s_wdata,
    input  wire [3:0]  s_wstrb,
    input  wire        s_wvalid,
    output reg         s_wready = 1'b1,

    // AXI3 Write Response
    output reg  [11:0] s_bid = 12'd0,
    output wire [1:0]  s_bresp,
    output reg         s_bvalid = 1'b0,
    input  wire        s_bready,

    // AXI3 Read Address
    input  wire [11:0] s_arid,
    input  wire [31:0] s_araddr,
    input  wire        s_arvalid,
    output reg         s_arready = 1'b1,

    // AXI3 Read Data
    output reg  [11:0] s_rid = 12'd0,
    output reg  [31:0] s_rdata = 32'd0,
    output wire [1:0]  s_rresp,
    output wire        s_rlast,
    output reg         s_rvalid = 1'b0,
    input  wire        s_rready,

    // DUT hook (simple valid/data/done interface)
    output wire        dut_rst,
    output wire        dut_en,
    output wire [31:0] dut_seed_val,
    input  wire [31:0] dut_result
);
    assign s_bresp = 2'b00; // OKAY
    assign s_rresp = 2'b00; // OKAY
    assign s_rlast = 1'b1;

    reg        aw_seen = 1'b0, w_seen = 1'b0;
    reg [11:0] awid_r = 12'd0;
    reg [7:0]  awaddr_r = 8'd0;
    reg [31:0] wdata_r = 32'd0;

    reg [31:0] seed_r = 32'hACE1_BEEF;
    reg [31:0] work_items_r = DEFAULT_ITEMS;
    reg [31:0] remaining_r = 32'd0;
    reg [63:0] cycles_r = 64'd0;
    reg [31:0] lfsr_r = 32'hACE1_BEEF;
    reg        busy_r = 1'b0, done_r = 1'b0;
    reg        soft_rst_r = 1'b0;

    assign dut_rst      = (~aresetn) | soft_rst_r;
    assign dut_en       = busy_r;
    assign dut_seed_val = lfsr_r;

    // AXI Write channel (accept AW and W independently, emit single B)
    always @(posedge aclk) begin
        soft_rst_r <= 1'b0;
        if (!aresetn) begin
            s_awready    <= 1'b1;
            s_wready     <= 1'b1;
            s_bvalid     <= 1'b0;
            s_bid        <= 12'd0;
            aw_seen      <= 1'b0;
            w_seen       <= 1'b0;
            seed_r       <= 32'hACE1_BEEF;
            work_items_r <= DEFAULT_ITEMS;
            remaining_r  <= 32'd0;
            cycles_r     <= 64'd0;
            lfsr_r       <= 32'hACE1_BEEF;
            busy_r       <= 1'b0;
            done_r       <= 1'b0;
        end else begin
            // Capture AW
            if (s_awvalid && s_awready) begin
                awid_r    <= s_awid;
                awaddr_r  <= s_awaddr[7:0];
                aw_seen   <= 1'b1;
                s_awready <= 1'b0;
            end
            // Capture W
            if (s_wvalid && s_wready) begin
                wdata_r  <= s_wdata;
                w_seen   <= 1'b1;
                s_wready <= 1'b0;
            end
            // Commit write when both captured
            if (aw_seen && w_seen && !s_bvalid) begin
                case (awaddr_r[7:2])
                    6'h02: begin // 0x08 Control
                        if (wdata_r[1]) begin
                            soft_rst_r <= 1'b1;
                            busy_r     <= 1'b0;
                            done_r     <= 1'b0;
                            cycles_r   <= 64'd0;
                        end else if (wdata_r[0] && !busy_r) begin
                            busy_r      <= 1'b1;
                            done_r      <= 1'b0;
                            cycles_r    <= 64'd0;
                            remaining_r <= work_items_r;
                            lfsr_r      <= (seed_r == 32'd0) ? 32'hACE1_BEEF : seed_r;
                        end
                    end
                    6'h06: seed_r       <= wdata_r; // 0x18
                    6'h09: work_items_r <= wdata_r; // 0x24
                    default: ;
                endcase
                s_bid    <= awid_r;
                s_bvalid <= 1'b1;
                aw_seen  <= 1'b0;
                w_seen   <= 1'b0;
            end
            // Complete B handshake
            if (s_bvalid && s_bready) begin
                s_bvalid  <= 1'b0;
                s_awready <= 1'b1;
                s_wready  <= 1'b1;
            end

            // Workload execution step
            if (busy_r) begin
                cycles_r <= cycles_r + 64'd1;
                lfsr_r   <= {lfsr_r[30:0], lfsr_r[31] ^ lfsr_r[21] ^ lfsr_r[1] ^ lfsr_r[0]};
                if (remaining_r <= 32'd1) begin
                    busy_r      <= 1'b0;
                    done_r      <= 1'b1;
                    remaining_r <= 32'd0;
                end else begin
                    remaining_r <= remaining_r - 32'd1;
                end
            end
        end
    end

    // AXI Read channel
    always @(posedge aclk) begin
        if (!aresetn) begin
            s_arready <= 1'b1;
            s_rvalid  <= 1'b0;
            s_rid     <= 12'd0;
            s_rdata   <= 32'd0;
        end else begin
            if (s_arvalid && s_arready) begin
                s_arready <= 1'b0;
                s_rid     <= s_arid;
                s_rvalid  <= 1'b1;
                case (s_araddr[7:2])
                    6'h00: s_rdata <= DESIGN_ID;
                    6'h01: s_rdata <= IF_VERSION;
                    6'h02: s_rdata <= 32'd0;
                    6'h03: s_rdata <= {30'd0, done_r, busy_r};
                    6'h04: s_rdata <= cycles_r[31:0];
                    6'h05: s_rdata <= cycles_r[63:32];
                    6'h06: s_rdata <= seed_r;
                    6'h07: s_rdata <= 32'd0; // error count (reserved)
                    6'h08: s_rdata <= dut_result;
                    6'h09: s_rdata <= work_items_r;
                    default: s_rdata <= 32'hDEAD_BEEF;
                endcase
            end else if (s_rvalid && s_rready) begin
                s_rvalid  <= 1'b0;
                s_arready <= 1'b1;
            end
        end
    end
endmodule
`default_nettype wire
