`timescale 1ns/1ps

module x86_decode16_tb;
    localparam logic [2:0] DECODED     = 3'b100;
    localparam logic [2:0] NEED_MORE   = 3'b010;
    localparam logic [2:0] UNSUPPORTED = 3'b001;

    logic clk = 1'b0;
    logic reset = 1'b1;
    logic [31:0] rom_address = 32'd0;
    logic [23:0] instruction_bytes = 24'd0;
    logic [1:0] byte_count = 2'd0;

    wire [31:0] reset_fetch_address;
    wire        rom_valid;
    wire [7:0]  rom_data;
    wire        decoded, need_more_bytes, unsupported_opcode;
    wire [1:0]  instruction_length;
    wire [15:0] immediate;

    always #5 clk = ~clk;

    x86_reset_state reset_state (
        .clk(clk),
        .reset(reset),
        .cs_selector(),
        .cs_base(),
        .eip(),
        .fetch_physical_address(reset_fetch_address)
    );

    x86_reset_rom reset_rom (
        .physical_address(rom_address),
        .rom_valid(rom_valid),
        .rom_data(rom_data)
    );

    x86_decode16 decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .is_mov_r16_imm16(),
        .is_add_ax_imm16(),
        .is_sub_ax_imm16(),
        .is_hlt(),
        .need_more_bytes(need_more_bytes),
        .unsupported_opcode(unsupported_opcode),
        .instruction_length(instruction_length),
        .immediate(immediate),
        .destination_register()
    );

    task automatic read_rom_byte(
        input logic [31:0] address,
        output logic [7:0] data
    );
        rom_address = address;
        #1;
        if (rom_valid !== 1'b1)
            $fatal(1, "Expected a mapped ROM byte at %08h", address);
        data = rom_data;
    endtask

    task automatic expect_decode(
        input string       phase,
        input logic [2:0]  expected_status,
        input logic [1:0]  expected_length,
        input logic [15:0] expected_immediate
    );
        #1;
        if ({decoded, need_more_bytes, unsupported_opcode} !== expected_status ||
            instruction_length !== expected_length ||
            immediate !== expected_immediate)
            $fatal(1, "%s: status=%03b length=%0d immediate=%04h",
                   phase, {decoded, need_more_bytes, unsupported_opcode},
                   instruction_length, immediate);
    endtask

    initial begin
        @(negedge clk);
        reset = 1'b0;
        if (reset_fetch_address !== 32'hFFFF_FFF0)
            $fatal(1, "Expected reset fetch address FFFFFFF0, got %08h",
                   reset_fetch_address);

        expect_decode("Empty buffer", NEED_MORE, 2'd0, 16'h0000);

        read_rom_byte(reset_fetch_address, instruction_bytes[7:0]);
        byte_count = 2'd1;
        expect_decode("Opcode only", NEED_MORE, 2'd0, 16'h0000);

        read_rom_byte(reset_fetch_address + 32'd1, instruction_bytes[15:8]);
        byte_count = 2'd2;
        expect_decode("Opcode and low immediate byte", NEED_MORE, 2'd0, 16'h0000);

        read_rom_byte(reset_fetch_address + 32'd2, instruction_bytes[23:16]);
        byte_count = 2'd3;
        expect_decode("Firmware MOV AX", DECODED, 2'd3, 16'h1234);

        instruction_bytes = 24'h00_00_90;
        byte_count = 2'd1;
        expect_decode("NOP encoding", UNSUPPORTED, 2'd0, 16'h0000);

        instruction_bytes = 24'hFE_A5_B8;
        byte_count = 2'd3;
        expect_decode("Second MOV AX immediate", DECODED, 2'd3, 16'hFEA5);

        read_rom_byte(reset_fetch_address + 32'd3, instruction_bytes[7:0]);
        byte_count = 2'd1;
        expect_decode("Firmware HLT", DECODED, 2'd1, 16'h0000);

        byte_count = 2'd3;
        instruction_bytes = 24'h12_34_25;
        expect_decode("AND ready", DECODED, 2'd3, 16'h1234);
        instruction_bytes = 24'h56_78_0D;
        expect_decode("OR ready", DECODED, 2'd3, 16'h5678);
        instruction_bytes = 24'h9A_BC_35;
        expect_decode("XOR ready", DECODED, 2'd3, 16'h9ABC);
        instruction_bytes = 24'hDE_F0_A9;
        expect_decode("TEST ready", DECODED, 2'd3, 16'hDEF0);

        $display("R3-003 PASS (11 decode cases checked)");
        $finish;
    end
endmodule
