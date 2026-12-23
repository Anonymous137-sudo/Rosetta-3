`timescale 1ns/1ps

module x86_gpr16_tb;
    localparam logic [63:0] RESET_PATTERN = 64'hFEDC_BA98_7654_3210;
    localparam logic [31:0] RESET_EIP = 32'h0000_FFF0;
    localparam logic [2:0] DECODED     = 3'b100;
    localparam logic [2:0] NEED_MORE   = 3'b010;
    localparam logic [2:0] UNSUPPORTED = 3'b001;

    logic clk = 1'b0;
    logic reset = 1'b1;
    logic execute_request = 1'b0;
    logic [23:0] instruction_bytes = 24'h00_00_00;
    logic [1:0] byte_count = 2'd0;
    logic [7:0] firmware [0:31];
    logic [7:0][63:0] expected_gpr;

    wire        decoded, is_mov, is_hlt, need_more, unsupported;
    wire [1:0]  length;
    wire [15:0] immediate;
    wire [2:0]  destination;
    wire [7:0][63:0] gpr;
    wire [63:0] rax;
    wire [31:0] eip, cs_base, fetch_address;
    wire [15:0] cs_selector;
    wire        halted;

    x86_decode16 decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .is_mov_r16_imm16(is_mov),
        .is_add_ax_imm16(),
        .is_sub_ax_imm16(),
        .is_hlt(is_hlt),
        .need_more_bytes(need_more),
        .unsupported_opcode(unsupported),
        .instruction_length(length),
        .immediate(immediate),
        .destination_register(destination)
    );

    x86_execute16 #(.GPR_RESET_VALUE(RESET_PATTERN)) execution (
        .clk(clk),
        .reset(reset),
        .execute_request(execute_request),
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .rax(rax),
        .eip(eip),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .fetch_physical_address(fetch_address),
        .halted(halted),
        .gpr(gpr),
        .flags()
    );

    always #5 clk = ~clk;

    task automatic expect_decode(
        input string       phase,
        input logic [2:0]  expected_status,
        input logic [1:0]  expected_identity,
        input logic [1:0]  expected_length,
        input logic [2:0]  expected_destination,
        input logic [15:0] expected_immediate
    );
        #1;
        if ({decoded, need_more, unsupported} !== expected_status ||
            {is_mov, is_hlt} !== expected_identity ||
            length !== expected_length ||
            destination !== expected_destination ||
            immediate !== expected_immediate)
            $fatal(1, "%s: status=%03b identity=%02b length=%0d dst=%0d imm=%04h",
                   phase, {decoded, need_more, unsupported}, {is_mov, is_hlt},
                   length, destination, immediate);
    endtask

    task automatic expect_state(
        input string       phase,
        input logic [31:0] expected_eip,
        input logic        expected_halted
    );
        @(negedge clk);

        for (int index = 0; index < 8; index++) begin
            if (gpr[index] !== expected_gpr[index])
                $fatal(1, "%s: GPR[%0d]=%016h, expected %016h",
                       phase, index, gpr[index], expected_gpr[index]);
        end

        if (rax !== expected_gpr[0] || eip !== expected_eip ||
            halted !== expected_halted || cs_selector !== 16'hF000 ||
            cs_base !== 32'hFFFF_0000 ||
            fetch_address !== (32'hFFFF_0000 + expected_eip))
            $fatal(1, "%s: RAX=%016h EIP=%08h halted=%b CS=%04h base=%08h fetch=%08h",
                   phase, rax, eip, halted, cs_selector, cs_base, fetch_address);
    endtask

    task automatic run_program(input int program_index);
        int cursor;
        logic [2:0] register_index;
        logic [15:0] expected_immediate;
        logic [31:0] expected_eip;

        cursor = 16 * program_index;
        expected_eip = RESET_EIP;
        reset = 1'b0;
        execute_request = 1'b1;

        for (int slot = 0; slot < 4; slot++) begin
            register_index = {program_index[0], slot[1:0]};
            expected_immediate = 16'hA100 | {13'b0, register_index};
            instruction_bytes = {firmware[cursor + 2], firmware[cursor + 1],
                                 firmware[cursor]};
            byte_count = 2'd3;
            expect_decode("MOV r16", DECODED, 2'b10, 2'd3,
                          register_index, expected_immediate);

            expected_gpr[register_index] = {RESET_PATTERN[63:16], expected_immediate};
            expected_eip += 32'd3;
            expect_state("MOV write and register isolation", expected_eip, 1'b0);
            cursor += 3;
        end

        instruction_bytes = {16'h0000, firmware[cursor]};
        byte_count = 2'd1;
        expect_decode("HLT", DECODED, 2'b01, 2'd1, 3'd0, 16'h0000);
        expected_eip += 32'd1;
        expect_state("HLT preserves all GPRs", expected_eip, 1'b1);

        instruction_bytes = 24'hDE_AD_B8;
        byte_count = 2'd3;
        expect_decode("Valid MOV while halted", DECODED, 2'b10, 2'd3,
                      3'd0, 16'hDEAD);
        expect_state("MOV request blocked while halted", expected_eip, 1'b1);

        instruction_bytes = 24'h00_00_F4;
        byte_count = 2'd1;
        expect_state("Second HLT request blocked", expected_eip, 1'b1);

        // Leave execute_request asserted to check reset priority.
        reset = 1'b1;
        expected_gpr = {8{RESET_PATTERN}};
        expect_state("Reset after HLT", RESET_EIP, 1'b0);
    endtask

    initial begin
        $readmemh("gpr_validation.hex", firmware);
        expected_gpr = {8{RESET_PATTERN}};
        expect_state("Initial reset", RESET_EIP, 1'b0);

        reset = 1'b0;
        execute_request = 1'b1;
        instruction_bytes = 24'h00_04_BC;
        byte_count = 2'd2;
        expect_decode("Incomplete MOV SP", NEED_MORE, 2'b00, 2'd0, 3'd0, 16'h0000);
        expect_state("Incomplete MOV holds state", RESET_EIP, 1'b0);

        instruction_bytes = 24'h00_00_90;
        byte_count = 2'd1;
        expect_decode("Unsupported NOP", UNSUPPORTED, 2'b00, 2'd0, 3'd0, 16'h0000);
        expect_state("Unsupported NOP holds state", RESET_EIP, 1'b0);

        run_program(0);
        run_program(1);

        $display("R3-007 PASS (8 GPR destinations, isolation, upper bits, and HLT hold)");
        $finish;
    end
endmodule
