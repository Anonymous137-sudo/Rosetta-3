`timescale 1ns/1ps

module x86_integer_decode16_tb;

    import x86_integer16_pkg::*;

    logic [47:0] instruction_bytes;
    logic [3:0] byte_count;
    logic [7:0] cl;

    wire recognized;
    wire complete;
    wire invalid_extension;

    wire integer_operation_t operation;

    wire [3:0] instruction_length;

    wire [1:0] mode;
    wire [2:0] reg_index;
    wire [2:0] rm_index;

    wire [15:0] displacement;
    wire direct_offset;

    wire memory_operand;
    wire destination_is_rm;

    wire immediate_present;
    wire [15:0] immediate;

    wire [7:0] shift_count;

    wire write_result;
    wire write_pair;
    wire memory_writeback;

    int unsigned checks;

    x86_integer_decode16 dut (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .cl(cl),

        .recognized(recognized),
        .complete(complete),
        .invalid_extension(invalid_extension),

        .operation(operation),
        .instruction_length(instruction_length),

        .mode(mode),
        .reg_index(reg_index),
        .rm_index(rm_index),

        .displacement(displacement),
        .direct_offset(direct_offset),

        .memory_operand(memory_operand),
        .destination_is_rm(destination_is_rm),

        .immediate_present(immediate_present),
        .immediate(immediate),

        .shift_count(shift_count),

        .write_result(write_result),
        .write_pair(write_pair),
        .memory_writeback(memory_writeback)
    );

    task automatic verify_decode(
        input logic [47:0] bytes,
        input logic [3:0] length_expected,
        input integer_operation_t expected_op
    );

        instruction_bytes = bytes;

        for (
            int i = 0;
            i < int'(length_expected);
            i++
        ) begin

            byte_count = i[3:0];

            #1;

            if (
                complete ||
                invalid_extension ||
                memory_operand ||
                memory_writeback ||
                write_result ||
                write_pair
            )
                $fatal(
                    1,
                    "Premature decode bytes=%h count=%0d",
                    bytes,
                    i
                );

        end

        byte_count = length_expected;

        #1;

        if (
            !recognized ||
            !complete ||
            invalid_extension ||
            operation !== expected_op ||
            instruction_length !== length_expected
        )
            $fatal(
                1,
                "Decode mismatch bytes=%h op=%0d length=%0d",
                bytes,
                operation,
                instruction_length
            );

        checks++;

    endtask

    task automatic reject_extension(
        input logic [47:0] bytes
    );

        instruction_bytes = bytes;
        byte_count = 4'd2;

        #1;

        if (
            !recognized ||
            !invalid_extension ||
            complete ||
            memory_operand ||
            memory_writeback ||
            write_result ||
            write_pair
        )
            $fatal(
                1,
                "Invalid extension accepted %h",
                bytes
            );

        checks++;

    endtask

    initial begin

        checks = 0;
        cl = 8'hFF;

        // ADD BX, CX using the r/m destination form.

        verify_decode(
            48'h00000000CB01,
            4'd2,
            INT_ADD
        );

        if (
            rm_index !== 3'd3 ||
            reg_index !== 3'd1 ||
            !destination_is_rm ||
            memory_operand ||
            !write_result
        )
            $fatal(1, "ADD register direction");

        // ADD CX, BX using the register destination form.

        verify_decode(
            48'h00000000CB03,
            4'd2,
            INT_ADD
        );

        if (
            destination_is_rm ||
            rm_index !== 3'd3 ||
            reg_index !== 3'd1
        )
            $fatal(1, "Reverse ADD direction");

        // ADD word [BX+SI+1234h],5678h

        verify_decode(
            48'h567812348081,
            4'd6,
            INT_ADD
        );

        if (
            displacement !== 16'h1234 ||
            immediate !== 16'h5678 ||
            !immediate_present ||
            !memory_operand ||
            !memory_writeback
        )
            $fatal(1, "Six-byte acquisition");

        // SUB word [BP-16],-128

        verify_decode(
            48'h000080F06E83,
            4'd4,
            INT_SUB
        );

        if (
            displacement !== 16'hFFF0 ||
            immediate !== 16'hFF80 ||
            rm_index !== 3'd6 ||
            !memory_writeback
        )
            $fatal(1, "Signed displacement/immediate");

        // CMP word [1234h],5678h

        verify_decode(
            48'h567812343E81,
            4'd6,
            INT_CMP
        );

        if (
            !direct_offset ||
            !memory_operand ||
            memory_writeback ||
            write_result ||
            write_pair ||
            immediate !== 16'h5678
        )
            $fatal(1, "CMP writeback");

        // TEST [BX],AX

        verify_decode(
            48'h000000000785,
            4'd2,
            INT_TEST
        );

        if (
            !memory_operand ||
            memory_writeback ||
            write_result
        )
            $fatal(1, "TEST writeback");

        // Every primary arithmetic operation.

        for (int i = 0; i < 8; i++) begin

            verify_decode(
                {
                    32'd0,
                    8'hC1,
                    2'b00,
                    i[2:0],
                    3'b001
                },
                4'd2,
                integer_operation_t'(i[4:0])
            );

            if (!destination_is_rm)
                $fatal(1, "Primary direction 01");

            verify_decode(
                {
                    32'd0,
                    8'hC1,
                    2'b00,
                    i[2:0],
                    3'b011
                },
                4'd2,
                integer_operation_t'(i[4:0])
            );

            if (destination_is_rm)
                $fatal(1, "Primary direction 03");

            // Group 1 imm16.

            verify_decode(
                {
                    16'd0,
                    16'hBEEF,
                    2'b11,
                    i[2:0],
                    3'b011,
                    8'h81
                },
                4'd4,
                integer_operation_t'(i[4:0])
            );

            if (immediate !== 16'hBEEF)
                $fatal(1, "Group 81 immediate");

            // Group 1 sign-extended imm8.

            verify_decode(
                {
                    24'd0,
                    8'hFF,
                    2'b11,
                    i[2:0],
                    3'b011,
                    8'h83
                },
                4'd3,
                integer_operation_t'(i[4:0])
            );

            if (immediate !== 16'hFFFF)
                $fatal(1, "Group 83 immediate");

            // INC and DEC register encodings.

            verify_decode(
                {
                    40'd0,
                    5'b01000,
                    i[2:0]
                },
                4'd1,
                INT_INC
            );

            if (rm_index !== i[2:0])
                $fatal(1, "INC register");

            verify_decode(
                {
                    40'd0,
                    5'b01001,
                    i[2:0]
                },
                4'd1,
                INT_DEC
            );

            if (rm_index !== i[2:0])
                $fatal(1, "DEC register");

        end

        // F7 /2 through /7.

        verify_decode(
            48'h00000000D0F7,
            4'd2,
            INT_NOT
        );

        verify_decode(
            48'h00000000D8F7,
            4'd2,
            INT_NEG
        );

        verify_decode(
            48'h00000000E0F7,
            4'd2,
            INT_MUL
        );

        if (!write_pair || write_result)
            $fatal(1, "MUL pair destination");

        verify_decode(
            48'h00000000E8F7,
            4'd2,
            INT_IMUL
        );

        verify_decode(
            48'h00000000F0F7,
            4'd2,
            INT_DIV
        );

        verify_decode(
            48'h00000000F8F7,
            4'd2,
            INT_IDIV
        );

        // D1 /4 SHL AX,1

        verify_decode(
            48'h00000000E0D1,
            4'd2,
            INT_SHL
        );

        if (shift_count !== 8'd1)
            $fatal(1, "Implicit shift count");

        // D3 /5 SHR AX,CL

        verify_decode(
            48'h00000000E8D3,
            4'd2,
            INT_SHR
        );

        if (shift_count !== 8'hFF)
            $fatal(1, "CL shift count");

        // C1 /7 SAR AX,17

        verify_decode(
            48'h00000011F8C1,
            4'd3,
            INT_SAR
        );

        if (shift_count !== 8'd17)
            $fatal(1, "Immediate shift count");

        // All supported rotation selectors.

        verify_decode(
            48'h00000000C0D1,
            4'd2,
            INT_ROL
        );

        verify_decode(
            48'h00000000C8D1,
            4'd2,
            INT_ROR
        );

        verify_decode(
            48'h00000000D0D1,
            4'd2,
            INT_RCL
        );

        verify_decode(
            48'h00000000D8D1,
            4'd2,
            INT_RCR
        );

        // Explicitly unsupported extensions.

        reject_extension(48'h00000000C0F7);
        reject_extension(48'h00000000C8F7);
        reject_extension(48'h00000000F0D1);
        reject_extension(48'h00000000F0D3);
        reject_extension(48'h00000000F0C1);

        // Existing instruction families must remain
        // outside the new decoder's ownership.

        for (int opcode = 0; opcode < 256; opcode++) begin

            instruction_bytes = {
                40'd0,
                opcode[7:0]
            };

            byte_count = 4'd1;

            #1;

            case (opcode[7:0])

                8'h05,
                8'h0D,
                8'h25,
                8'h2D,
                8'h35,
                8'h50,
                8'h58,
                8'h70,
                8'h75,
                8'h89,
                8'h8B,
                8'h90,
                8'hA1,
                8'hA3,
                8'hA9,
                8'hB8,
                8'hC2,
                8'hC3,
                8'hE8,
                8'hE9,
                8'hEB,
                8'hF4: begin

                    if (recognized)
                        $fatal(
                            1,
                            "Legacy opcode collision %h",
                            opcode[7:0]
                        );

                end

                default: begin
                end

            endcase

        end

        $display(
            "R3-014 INTEGER DECODER PASS checks=%0d",
            checks
        );

        $finish;

    end

endmodule