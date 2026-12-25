`timescale 1ns/1ps

module x86_execute16_tb;
    localparam logic [31:0] RESET_EIP = 32'h0000_FFF0;
    localparam logic [31:0] RESET_FETCH = 32'hFFFF_FFF0;
    localparam logic [31:0] AFTER_MOV_EIP = 32'h0000_FFF3;
    localparam logic [31:0] AFTER_MOV_FETCH = 32'hFFFF_FFF3;

    logic clk = 1'b0;
    logic reset = 1'b1;
    logic execute_request = 1'b0;
    logic [23:0] instruction_bytes = 24'h00_00_00;
    logic [1:0] byte_count = 2'd0;
    logic [31:0] rom_offset = 32'd0;

    wire [63:0] rax;
    wire [31:0] eip;
    wire [15:0] cs_selector;
    wire [31:0] cs_base;
    wire [31:0] fetch_physical_address;
    wire        rom_valid;
    wire [7:0]  rom_data;

    x86_execute16 dut (
        .clk(clk),
        .reset(reset),
        .execute_request(execute_request),
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .rax(rax),
        .eip(eip),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .fetch_physical_address(fetch_physical_address),
        .halted(),
        .gpr(),
        .flags()
    );

    x86_reset_rom reset_rom (
        .physical_address(fetch_physical_address + rom_offset),
        .rom_valid(rom_valid),
        .rom_data(rom_data)
    );

    always #5 clk = ~clk;

    task automatic read_rom_byte(
        input  logic [31:0] offset,
        output logic [7:0]  data
    );
        rom_offset = offset;
        #1;
        if (rom_valid !== 1'b1)
            $fatal(1, "Expected ROM byte at %08h", fetch_physical_address + offset);
        data = rom_data;
    endtask

    task automatic expect_state(
        input string       phase,
        input logic [63:0] expected_rax,
        input logic [31:0] expected_eip,
        input logic [31:0] expected_fetch
    );
        if (rax !== expected_rax || eip !== expected_eip ||
            fetch_physical_address !== expected_fetch) begin
            $fatal(1,
                   "%s: got RAX=%016h EIP=%08h fetch=%08h, expected %016h/%08h/%08h",
                   phase, rax, eip, fetch_physical_address,
                   expected_rax, expected_eip, expected_fetch);
        end

        if (cs_selector !== 16'hF000 || cs_base !== 32'hFFFF_0000)
            $fatal(1, "%s: got CS=%04h base=%08h", phase, cs_selector, cs_base);
    endtask

    initial begin
        @(negedge clk);
        expect_state("Initial reset", 64'd0, RESET_EIP, RESET_FETCH);

        

        reset = 1'b0;
        read_rom_byte(32'd0, instruction_bytes[7:0]);
        read_rom_byte(32'd1, instruction_bytes[15:8]);
        byte_count = 2'd2;
        execute_request = 1'b1;
        @(negedge clk);
        expect_state("Incomplete MOV", 64'd0, RESET_EIP, RESET_FETCH);

        execute_request = 1'b0;
        read_rom_byte(32'd2, instruction_bytes[23:16]);
        byte_count = 2'd3;
        @(negedge clk);
        expect_state("Complete MOV without request", 64'd0, RESET_EIP, RESET_FETCH);

        execute_request = 1'b1;
        @(negedge clk);
        expect_state("Executed MOV", 64'h1234, AFTER_MOV_EIP, AFTER_MOV_FETCH);

        
        execute_request = 1'b0;
        read_rom_byte(32'd1, instruction_bytes[7:0]);
        if (instruction_bytes[7:0] !== 8'h90)
        $fatal(1, "Expected NOP at physical address FFFFFFF4");

        byte_count = 2'd1;
        execute_request = 1'b1;
        @(negedge clk);
        expect_state("Unsupported NOP", 64'h1234, AFTER_MOV_EIP, AFTER_MOV_FETCH);
        
         

        instruction_bytes = 24'h12_34_B8;
        byte_count = 2'd3;
        reset = 1'b1;
        // Keep execute_request asserted to verify reset priority.
        @(negedge clk);
        expect_state("Reset after execution", 64'd0, RESET_EIP, RESET_FETCH);

        $display("R3-004 PASS (6 state checks)");
        $finish;
    end
endmodule
