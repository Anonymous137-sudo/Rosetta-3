`timescale 1ns/1ps

module x86_logical16_tb;
    import x86_alu16_pkg::*;

    localparam logic [63:0] GPR_SEED   = 64'hFEDC_BA98_7654_8000;
    localparam logic [15:0] FLAGS_SEED = 16'h0ED7;
    localparam logic [31:0] RESET_EIP  = 32'h0000_FFF0;
    localparam logic [3:0][7:0] LOGICAL_OPCODES =
        {8'hA9, 8'h35, 8'h0D, 8'h25};

    logic clk = 1'b0;
    logic direct_reset = 1'b1;
    logic direct_request = 1'b0;
    logic [23:0] direct_bytes = 24'd0;
    logic [1:0] direct_count = 2'd0;
    logic direct_done = 1'b0;

    wire [7:0][63:0] direct_gpr;
    wire [63:0] direct_rax;
    wire [31:0] direct_eip, direct_cs_base, direct_fetch;
    wire [15:0] direct_cs, direct_flags;
    wire        direct_halted;
    wire        direct_decoded, direct_need_more, direct_unsupported;
    wire        direct_is_mov, direct_is_hlt;
    wire [1:0]  direct_length;
    wire [15:0] direct_immediate;
    alu_operation_t direct_operation;

    logic auto_reset = 1'b1;
    logic auto_done = 1'b0;
    int unsigned auto_commits = 0;

    wire [63:0] auto_rax;
    wire [31:0] auto_eip, auto_cs_base, auto_fetch;
    wire [15:0] auto_cs, auto_flags;
    wire        auto_commit, auto_halted, auto_unsupported, auto_fault;

    always #5 clk = ~clk;

    x86_decode16_operation direct_decoder (
        .instruction_bytes(direct_bytes),
        .byte_count(direct_count),
        .decoded(direct_decoded),
        .is_mov_r16_imm16(direct_is_mov),
        .is_hlt(direct_is_hlt),
        .need_more_bytes(direct_need_more),
        .unsupported_opcode(direct_unsupported),
        .instruction_length(direct_length),
        .immediate(direct_immediate),
        .destination_register(),
        .operation(direct_operation)
    );

    x86_execute16 #(
        .GPR_RESET_VALUE(GPR_SEED),
        .FLAGS_RESET_VALUE(FLAGS_SEED)
    ) direct (
        .clk(clk),
        .reset(direct_reset),
        .execute_request(direct_request),
        .instruction_bytes(direct_bytes),
        .byte_count(direct_count),
        .rax(direct_rax),
        .eip(direct_eip),
        .cs_selector(direct_cs),
        .cs_base(direct_cs_base),
        .fetch_physical_address(direct_fetch),
        .halted(direct_halted),
        .gpr(direct_gpr),
        .flags(direct_flags)
    );

    x86_sequencer16 #(.ROM_FILE("logical_rom.hex")) autonomous (
        .clk(clk),
        .reset(auto_reset),
        .rax(auto_rax),
        .eip(auto_eip),
        .cs_selector(auto_cs),
        .cs_base(auto_cs_base),
        .fetch_physical_address(auto_fetch),
        .commit_pulse(auto_commit),
        .unsupported_instruction(auto_unsupported),
        .unsupported_byte(),
        .fetch_fault(auto_fault),
        .halted(auto_halted),
        .flags(auto_flags)
    );

    task automatic drive_direct(
        input logic [7:0]  opcode,
        input logic [15:0] operand,
        input logic [1:0]  available_bytes
    );
        direct_bytes   = {operand, opcode};
        direct_count   = available_bytes;
        direct_request = 1'b1;
    endtask

    task automatic expect_logical_decode(
        input string          phase,
        input alu_operation_t expected_operation,
        input logic           expected_complete,
        input logic [15:0]    expected_immediate
    );
        #1;
        if (direct_operation !== expected_operation ||
            direct_decoded !== expected_complete ||
            direct_need_more !== !expected_complete ||
            direct_unsupported !== 1'b0 ||
            direct_is_mov !== 1'b0 || direct_is_hlt !== 1'b0 ||
            direct_length !== (expected_complete ? 2'd3 : 2'd0) ||
            direct_immediate !== expected_immediate)
            $fatal(1, "%s: op=%0d decoded=%b more=%b unsupported=%b length=%0d imm=%04h",
                   phase, direct_operation, direct_decoded, direct_need_more,
                   direct_unsupported, direct_length, direct_immediate);
    endtask

    task automatic expect_direct(
        input string       phase,
        input logic [15:0] expected_ax,
        input logic [15:0] expected_flags,
        input logic [31:0] expected_eip,
        input logic        expected_halted
    );
        logic [63:0] expected_rax;

        @(negedge clk);
        expected_rax = {GPR_SEED[63:16], expected_ax};

        if (direct_rax !== expected_rax || direct_gpr[0] !== expected_rax ||
            direct_flags !== expected_flags || direct_eip !== expected_eip ||
            direct_halted !== expected_halted || direct_cs !== 16'hF000 ||
            direct_cs_base !== 32'hFFFF_0000 ||
            direct_fetch !== (32'hFFFF_0000 + expected_eip))
            $fatal(1, "%s: RAX=%016h FLAGS=%04h EIP=%08h halted=%b",
                   phase, direct_rax, direct_flags, direct_eip, direct_halted);

        for (int index = 1; index < 8; index++) begin
            if (direct_gpr[index] !== GPR_SEED)
                $fatal(1, "%s: GPR[%0d] changed to %016h",
                       phase, index, direct_gpr[index]);
        end
    endtask

    task automatic expect_autonomous(
        input string       phase,
        input logic [15:0] expected_ax,
        input logic [15:0] expected_flags,
        input logic [31:0] expected_eip,
        input logic        expected_commit,
        input logic        expected_halted
    );
        @(negedge clk);

        if (auto_rax !== {48'd0, expected_ax} ||
            auto_flags !== expected_flags || auto_eip !== expected_eip ||
            auto_commit !== expected_commit || auto_halted !== expected_halted ||
            auto_unsupported !== 1'b0 || auto_fault !== 1'b0 ||
            auto_cs !== 16'hF000 || auto_cs_base !== 32'hFFFF_0000 ||
            auto_fetch !== (32'hFFFF_0000 + expected_eip))
            $fatal(1, "%s: RAX=%016h FLAGS=%04h EIP=%08h commit=%b halted=%b unsupported=%b fault=%b",
                   phase, auto_rax, auto_flags, auto_eip, auto_commit,
                   auto_halted, auto_unsupported, auto_fault);

        if (auto_commit)
            auto_commits++;
    endtask

    initial begin
        expect_direct("Seeded reset", 16'h8000, FLAGS_SEED, RESET_EIP, 1'b0);
        direct_reset = 1'b0;

        for (int index = 0; index < 4; index++) begin
            for (int count = 1; count <= 2; count++) begin
                drive_direct(LOGICAL_OPCODES[index], 16'h1234, count[1:0]);
                expect_logical_decode("Truncated logical opcode",
                                      ALU_NONE, 1'b0, 16'h0000);
                expect_direct("Truncated instruction holds state",
                              16'h8000, FLAGS_SEED, RESET_EIP, 1'b0);
            end
        end

        drive_direct(8'h25, 16'h0000, 2'd3);
        expect_logical_decode("AND identity", ALU_AND, 1'b1, 16'h0000);
        expect_direct("AND clears CF and OF, preserves AF",
                      16'h0000, 16'h0656, 32'h0000_FFF3, 1'b0);

        drive_direct(8'h0D, 16'h8001, 2'd3);
        expect_logical_decode("OR identity", ALU_OR, 1'b1, 16'h8001);
        expect_direct("OR sets SF with odd low-byte parity",
                      16'h8001, 16'h0692, 32'h0000_FFF6, 1'b0);

        drive_direct(8'h35, 16'h8002, 2'd3);
        expect_logical_decode("XOR identity", ALU_XOR, 1'b1, 16'h8002);
        expect_direct("XOR produces a positive result with even parity",
                      16'h0003, 16'h0616, 32'h0000_FFF9, 1'b0);

        drive_direct(8'hA9, 16'h8000, 2'd3);
        expect_logical_decode("TEST identity", ALU_TEST, 1'b1, 16'h8000);
        expect_direct("TEST sets ZF and preserves the entire register bank",
                      16'h0003, 16'h0656, 32'h0000_FFFC, 1'b0);

        drive_direct(8'hF4, 16'h0000, 2'd1);
        expect_direct("HLT preserves FLAGS and GPRs",
                      16'h0003, 16'h0656, 32'h0000_FFFD, 1'b1);

        drive_direct(8'h0D, 16'h4000, 2'd3);
        expect_logical_decode("Valid OR while halted", ALU_OR, 1'b1, 16'h4000);
        expect_direct("Halted OR request holds state",
                      16'h0003, 16'h0656, 32'h0000_FFFD, 1'b1);

        // Keep the complete OR request asserted through reset.
        direct_reset = 1'b1;
        expect_direct("Reset recovery", 16'h8000, FLAGS_SEED, RESET_EIP, 1'b0);
        direct_request = 1'b0;
        direct_done = 1'b1;
    end

    initial begin
        expect_autonomous("Reset", 16'h0000, 16'h0002, RESET_EIP, 1'b0, 1'b0);
        auto_reset = 1'b0;

        repeat (3)
            expect_autonomous("Acquire OR", 16'h0000, 16'h0002,
                              RESET_EIP, 1'b0, 1'b0);
        expect_autonomous("Commit OR", 16'h8001, 16'h0082,
                          32'h0000_FFF3, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Acquire AND", 16'h8001, 16'h0082,
                              32'h0000_FFF3, 1'b0, 1'b0);
        expect_autonomous("Commit AND", 16'h0001, 16'h0002,
                          32'h0000_FFF6, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Acquire XOR", 16'h0001, 16'h0002,
                              32'h0000_FFF6, 1'b0, 1'b0);
        expect_autonomous("Commit XOR", 16'h0003, 16'h0006,
                          32'h0000_FFF9, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Acquire TEST", 16'h0003, 16'h0006,
                              32'h0000_FFF9, 1'b0, 1'b0);
        expect_autonomous("Commit TEST", 16'h0003, 16'h0046,
                          32'h0000_FFFC, 1'b1, 1'b0);

        expect_autonomous("Acquire HLT", 16'h0003, 16'h0046,
                          32'h0000_FFFC, 1'b0, 1'b0);
        expect_autonomous("Commit HLT", 16'h0003, 16'h0046,
                          32'h0000_FFFD, 1'b1, 1'b1);

        repeat (4)
            expect_autonomous("Hold halted", 16'h0003, 16'h0046,
                              32'h0000_FFFD, 1'b0, 1'b1);

        if (auto_commits != 5)
            $fatal(1, "Expected five autonomous commits, got %0d", auto_commits);

        auto_done = 1'b1;
    end

    initial begin
        wait (direct_done && auto_done);
        $display("R3-009 PASS (four logical identities, FLAGS, TEST, and five autonomous commits)");
        $finish;
    end
endmodule