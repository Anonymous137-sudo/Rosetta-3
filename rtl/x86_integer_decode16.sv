module x86_integer_decode16 (
    input logic [47:0] instruction_bytes,
    input logic [3:0]  byte_count,
    input logic [7:0] cl,

    output logic recognized,
    output logic complete,
    output logic invalid_extension,

    output x86_integer16_pkg::integer_operation_t operation,

    output logic [3:0] instruction_length,

    output logic [1:0] mode,
    output logic [2:0] reg_index,
    output logic [2:0] rm_index,

    output logic [15:0] displacement,
    output logic direct_offset,

    output logic memory_operand,
    output logic destination_is_rm,

    output logic immediate_present,
    output logic [15:0] immediate,

    output logic [7:0] shift_count,

    output logic write_result,
    output logic write_pair,
    output logic memory_writeback
);

    import x86_integer16_pkg::*;

    wire [7:0] opcode = instruction_bytes[7:0];

    wire primary =
        opcode[7:6] == 2'b00 &&
        opcode[2] == 1'b0 &&
        opcode[0] == 1'b1;

    wire group1 =
        opcode == 8'h81 ||
        opcode == 8'h83;

    wire group2 =
        opcode == 8'hD1 ||
        opcode == 8'hD3 ||
        opcode == 8'hC1;

    wire group3 =
        opcode == 8'hF7;

    wire legacy_inc_dec =
        opcode[7:4] == 4'h4;

    wire test_opcode =
        opcode == 8'h85;

    logic [3:0] displacement_bytes;
    logic [3:0] immediate_bytes;
    logic [3:0] immediate_position;

    logic [15:0] immediate_word;

    always_comb begin

        recognized = 1'b0;
        complete = 1'b0;
        invalid_extension = 1'b0;

        operation = INT_NONE;

        instruction_length = 4'd0;

        mode = instruction_bytes[15:14];
        reg_index = instruction_bytes[13:11];
        rm_index = instruction_bytes[10:8];

        displacement = 16'd0;
        direct_offset = 1'b0;

        memory_operand = 1'b0;
        destination_is_rm = 1'b0;

        immediate_present = 1'b0;
        immediate = 16'd0;

        shift_count = 8'd0;

        displacement_bytes = 4'd0;
        immediate_bytes = 4'd0;
        immediate_position = 4'd0;
        immediate_word = 16'd0;

        write_result = 1'b0;
        write_pair = 1'b0;
        memory_writeback = 1'b0;

        if (byte_count != 0) begin

            recognized =
                primary ||
                group1 ||
                group2 ||
                group3 ||
                legacy_inc_dec ||
                test_opcode;

            // The 40h-4Fh interpretation is specific to
            // the currently modeled legacy execution mode.

            if (legacy_inc_dec) begin

                operation =
                    opcode[3] ? INT_DEC : INT_INC;

                instruction_length = 4'd1;

                mode = 2'b11;
                rm_index = opcode[2:0];

                destination_is_rm = 1'b1;

                complete = byte_count == 4'd1;

            end else if (recognized && byte_count >= 4'd2) begin

                direct_offset =
                    mode == 2'b00 &&
                    rm_index == 3'd6;

                case (mode)

                    2'b00: begin
                        if (direct_offset)
                            displacement_bytes = 4'd2;
                    end

                    2'b01:
                        displacement_bytes = 4'd1;

                    2'b10:
                        displacement_bytes = 4'd2;

                    default:
                        displacement_bytes = 4'd0;

                endcase

                case (displacement_bytes)

                    4'd1:
                        displacement = {
                            {8{instruction_bytes[23]}},
                            instruction_bytes[23:16]
                        };

                    4'd2:
                        displacement =
                            instruction_bytes[31:16];

                    default:
                        displacement = 16'd0;

                endcase

                if (primary) begin

                    operation =
                        integer_operation_t'({
                            2'b00,
                            opcode[5:3]
                        });

                    destination_is_rm = !opcode[1];

                end else if (test_opcode) begin

                    operation = INT_TEST;
                    destination_is_rm = 1'b1;

                end else if (group1) begin

                    operation =
                        integer_operation_t'({
                            2'b00,
                            reg_index
                        });

                    destination_is_rm = 1'b1;

                    immediate_bytes =
                        opcode == 8'h81
                        ? 4'd2
                        : 4'd1;

                end else if (group2) begin

                    destination_is_rm = 1'b1;

                    case (reg_index)

                        3'd0: operation = INT_ROL;
                        3'd1: operation = INT_ROR;
                        3'd2: operation = INT_RCL;
                        3'd3: operation = INT_RCR;
                        3'd4: operation = INT_SHL;
                        3'd5: operation = INT_SHR;
                        3'd7: operation = INT_SAR;

                        default: begin
                            operation = INT_NONE;
                            invalid_extension = 1'b1;
                        end

                    endcase

                    case (opcode)

                        8'hD1:
                            shift_count = 8'd1;

                        8'hD3:
                            shift_count = cl;

                        8'hC1:
                            immediate_bytes = 4'd1;

                        default:
                            shift_count = 8'd0;

                    endcase

                end else if (group3) begin

                    destination_is_rm = 1'b1;

                    case (reg_index)

                        3'd2: operation = INT_NOT;
                        3'd3: operation = INT_NEG;
                        3'd4: operation = INT_MUL;
                        3'd5: operation = INT_IMUL;
                        3'd6: operation = INT_DIV;
                        3'd7: operation = INT_IDIV;

                        default: begin
                            operation = INT_NONE;
                            invalid_extension = 1'b1;
                        end

                    endcase

                end

                immediate_position =
                    4'd2 + displacement_bytes;

                case (immediate_position)

                    4'd2:
                        immediate_word =
                            instruction_bytes[31:16];

                    4'd3:
                        immediate_word =
                            instruction_bytes[39:24];

                    4'd4:
                        immediate_word =
                            instruction_bytes[47:32];

                    default:
                        immediate_word = 16'd0;

                endcase

                immediate_present =
                    immediate_bytes != 0;

                if (group1) begin

                    if (opcode == 8'h83)
                        immediate = {
                            {8{immediate_word[7]}},
                            immediate_word[7:0]
                        };
                    else
                        immediate = immediate_word;

                end

                if (opcode == 8'hC1)
                    shift_count = immediate_word[7:0];

                instruction_length =
                    4'd2 +
                    displacement_bytes +
                    immediate_bytes;

                complete =
                    !invalid_extension &&
                    byte_count == instruction_length;

                memory_operand =
                    complete && mode != 2'b11;

            end

        end

        if (complete) begin

            case (operation)

                INT_CMP,
                INT_TEST: begin
                    write_result = 1'b0;
                    write_pair = 1'b0;
                end

                INT_MUL,
                INT_IMUL,
                INT_DIV,
                INT_IDIV: begin
                    write_result = 1'b0;
                    write_pair = 1'b1;
                end

                default: begin
                    write_result = 1'b1;
                    write_pair = 1'b0;
                end

            endcase

            memory_writeback =
                memory_operand &&
                destination_is_rm &&
                write_result;

        end

    end

endmodule