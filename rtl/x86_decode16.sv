module x86_decode16 (
    input  logic [23:0] instruction_bytes,
    input  logic [1:0]  byte_count,
    output wire         decoded,
    output logic        is_mov_r16_imm16,
    output logic        is_add_ax_imm16,
    output logic        is_sub_ax_imm16,
    output logic        is_hlt,
    output logic        need_more_bytes,
    output logic        unsupported_opcode,
    output logic [1:0]  instruction_length,
    output logic [15:0] immediate,
    output logic [2:0]  destination_register
);

    wire [7:0] opcode = instruction_bytes[7:0];
    wire mov_opcode = opcode[7:3] == 5'b10111;
    wire add_opcode = opcode == 8'h05;
    wire sub_opcode = opcode == 8'h2D;

    assign decoded =
        is_mov_r16_imm16 || is_add_ax_imm16 || is_sub_ax_imm16 || is_hlt;

    always_comb begin
        is_mov_r16_imm16     = 1'b0;
        is_add_ax_imm16      = 1'b0;
        is_sub_ax_imm16      = 1'b0;
        is_hlt              = 1'b0;
        need_more_bytes      = 1'b0;
        unsupported_opcode   = 1'b0;
        instruction_length   = 2'd0;
        immediate            = 16'h0000;
        destination_register = 3'd0;

        if (byte_count == 2'd0) begin
            need_more_bytes = 1'b1;
        end else if (mov_opcode || add_opcode || sub_opcode) begin
            if (byte_count < 2'd3) begin
                need_more_bytes = 1'b1;
            end else begin
                is_mov_r16_imm16   = mov_opcode;
                is_add_ax_imm16    = add_opcode;
                is_sub_ax_imm16    = sub_opcode;
                instruction_length = 2'd3;
                immediate          = instruction_bytes[23:8];

                if (mov_opcode)
                    destination_register = opcode[2:0];
            end
        end else if (opcode == 8'hF4) begin
            is_hlt             = 1'b1;
            instruction_length = 2'd1;
        end else begin
            unsupported_opcode = 1'b1;
        end
    end

endmodule
