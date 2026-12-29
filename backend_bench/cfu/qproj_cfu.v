`default_nettype none
// CFU-Playground style wrapper (exact RISC-V Custom Function Unit handshake)
//   func_id = 0: set shift (inputs_0[3:0])
//   func_id = 1: kick 32->32 Q-proj tile
//   func_id = 2: read output word (inputs_0[2:0] -> 32b slice of y_out)
module qproj_cfu (
    input  wire         clk,
    input  wire         reset,
    input  wire         cmd_valid,
    output wire         cmd_ready,
    input  wire [9:0]   cmd_payload_function_id,
    input  wire [31:0]  cmd_payload_inputs_0,
    input  wire [31:0]  cmd_payload_inputs_1,
    output reg          rsp_valid,
    input  wire         rsp_ready,
    output reg  [31:0]  rsp_payload_outputs_0,
    input  wire [511:0] w_sm,
    input  wire [31:0]  x_sm,
    output wire [3:0]   w_addr,
    output wire [2:0]   x_addr
);
    reg  [3:0]   shift_r = 4'd8;
    reg          core_start = 1'b0;
    reg          running = 1'b0;
    wire         core_done;
    wire [255:0] y_out;

    assign cmd_ready = !running && !rsp_valid;

    qproj_ours u_core (
        .clk(clk), .rst(reset), .start(core_start),
        .w_sm(w_sm), .x_sm(x_sm), .shift(shift_r),
        .w_addr(w_addr), .x_addr(x_addr),
        .done(core_done), .y_out(y_out)
    );

    always @(posedge clk) begin
        if (reset) begin
            shift_r <= 4'd8; core_start <= 1'b0; running <= 1'b0;
            rsp_valid <= 1'b0; rsp_payload_outputs_0 <= 32'd0;
        end else begin
            core_start <= 1'b0;
            if (rsp_valid && rsp_ready) rsp_valid <= 1'b0;
            if (running && core_done) begin
                running <= 1'b0;
                rsp_valid <= 1'b1;
                rsp_payload_outputs_0 <= 32'd1;
            end
            if (cmd_valid && cmd_ready) begin
                case (cmd_payload_function_id[1:0])
                    2'd0: begin
                        shift_r <= cmd_payload_inputs_0[3:0];
                        rsp_valid <= 1'b1;
                        rsp_payload_outputs_0 <= 32'd0;
                    end
                    2'd1: begin
                        core_start <= 1'b1;
                        running <= 1'b1;
                    end
                    default: begin
                        rsp_valid <= 1'b1;
                        rsp_payload_outputs_0 <= y_out[(cmd_payload_inputs_0[2:0] * 32) +: 32];
                    end
                endcase
            end
        end
    end
endmodule
`default_nettype wire
