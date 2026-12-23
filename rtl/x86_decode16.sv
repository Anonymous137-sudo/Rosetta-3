 module x86_decode16 (
    input  logic [23:0] instruction_bytes,
    input  logic [1:0]  byte_count,
    output wire         decoded,
    output wire         is_mov_r16_imm16,
    output wire         is_add_ax_imm16,
    output wire         is_sub_ax_imm16,
    output wire         is_hlt,
    output wire         need_more_bytes,
    output wire         unsupported_opcode,
    output wire [1:0]   instruction_length,
    output wire [15:0]  immediate,
    output wire [2:0]   destination_register
);

    import x86_alu16_pkg::*;

    alu_operation_t operation;

    assign is_add_ax_imm16 = (operation == ALU_ADD);
    assign is_sub_ax_imm16 = (operation == ALU_SUB);

    x86_decode16_operation decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .is_mov_r16_imm16(is_mov_r16_imm16),
        .is_hlt(is_hlt),
        .need_more_bytes(need_more_bytes),
        .unsupported_opcode(unsupported_opcode),
        .instruction_length(instruction_length),
        .immediate(immediate),
        .destination_register(destination_register),
        .operation(operation)
    );

endmodule

module x86_decode16_operation (
    input  logic [23:0]                   instruction_bytes,
    input  logic [1:0]                    byte_count,
    output wire                           decoded,
    output logic                          is_mov_r16_imm16,
    output logic                          is_hlt,
    output logic                          need_more_bytes,
    output logic                          unsupported_opcode,
    output logic [1:0]                    instruction_length,
    output logic [15:0]                   immediate,
    output logic [2:0]                    destination_register,
    output x86_alu16_pkg::alu_operation_t operation
);

    import x86_alu16_pkg::*;

    wire [7:0] opcode = instruction_bytes[7:0];
    wire mov_opcode = (opcode[7:3] == 5'b10111);
    alu_operation_t opcode_operation;

    assign decoded = is_mov_r16_imm16 || is_hlt || (operation != ALU_NONE);

    always_comb begin
        case (opcode)
            8'h05:   opcode_operation = ALU_ADD;
            8'h2D:   opcode_operation = ALU_SUB;
            8'h25:   opcode_operation = ALU_AND;
            8'h0D:   opcode_operation = ALU_OR;
            8'h35:   opcode_operation = ALU_XOR;
            8'hA9:   opcode_operation = ALU_TEST;
            default: opcode_operation = ALU_NONE;
        endcase
    end

    always_comb begin
        is_mov_r16_imm16     = 1'b0;
        is_hlt               = 1'b0;
        need_more_bytes      = 1'b0;
        unsupported_opcode   = 1'b0;
        instruction_length   = 2'd0;
        immediate            = 16'h0000;
        destination_register = 3'd0;
        operation            = ALU_NONE;

        if (byte_count == 2'd0) begin
            need_more_bytes = 1'b1;
        end else if (mov_opcode || opcode_operation != ALU_NONE) begin
            if (byte_count < 2'd3) begin
                need_more_bytes = 1'b1;
            end else begin
                is_mov_r16_imm16   = mov_opcode;
                operation          = opcode_operation;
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
