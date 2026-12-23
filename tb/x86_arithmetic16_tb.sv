`timescale 1ns/1ps

module x86_arithmetic16_tb;
    localparam logic [63:0] GPR_SEED = 64'hFEDC_BA98_7654_3210;
    localparam logic [15:0] FLAGS_SEED = 16'h0602;
    localparam logic [31:0] RESET_EIP = 32'h0000_FFF0;

    logic clk = 1'b0;
    logic direct_reset = 1'b1;
    logic direct_request = 1'b0;
    logic [23:0] direct_bytes = 24'h00_00_00;
    logic [1:0] direct_count = 2'd0;
    logic direct_done = 1'b0;

    wire [7:0][63:0] direct_gpr;
    wire [63:0] direct_rax;
    wire [31:0] direct_eip, direct_cs_base, direct_fetch;
    wire [15:0] direct_cs, direct_flags;
    wire        direct_halted;

    logic auto_reset = 1'b1;
    logic auto_done = 1'b0;
    int unsigned auto_commits = 0;

    wire [63:0] auto_rax;
    wire [31:0] auto_eip, auto_cs_base, auto_fetch;
    wire [15:0] auto_cs, auto_flags;
    wire        auto_commit, auto_halted, auto_unsupported, auto_fault;

    always #5 clk = ~clk;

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

    x86_sequencer16 #(.ROM_FILE("arithmetic_rom.hex")) autonomous (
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

    task automatic issue_direct(
        input logic [7:0]  opcode,
        input logic [15:0] operand,
        input logic [1:0]  available_bytes
    );
        direct_bytes = {operand, opcode};
        direct_count = available_bytes;
        direct_request = 1'b1;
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

        if (auto_rax !== {48'h0000_0000_0000, expected_ax} ||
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
        expect_direct("Seeded reset", 16'h3210, 16'h0602, RESET_EIP, 1'b0);
        direct_reset = 1'b0;

        issue_direct(8'h05, 16'h0001, 2'd2);
        expect_direct("Incomplete ADD", 16'h3210, 16'h0602, RESET_EIP, 1'b0);

        issue_direct(8'hB8, 16'h000F, 2'd3);
        expect_direct("MOV AX", 16'h000F, 16'h0602, 32'h0000_FFF3, 1'b0);

        issue_direct(8'h05, 16'h0001, 2'd3);
        expect_direct("ADD auxiliary carry and odd parity",
                      16'h0010, 16'h0612, 32'h0000_FFF6, 1'b0);

        issue_direct(8'h2D, 16'h0001, 2'd3);
        expect_direct("SUB auxiliary borrow and even parity",
                      16'h000F, 16'h0616, 32'h0000_FFF9, 1'b0);

        issue_direct(8'hF4, 16'h0000, 2'd1);
        expect_direct("HLT preserves FLAGS",
                      16'h000F, 16'h0616, 32'h0000_FFFA, 1'b1);

        issue_direct(8'h05, 16'h0001, 2'd3);
        expect_direct("ADD blocked while halted",
                      16'h000F, 16'h0616, 32'h0000_FFFA, 1'b1);

        direct_reset = 1'b1;
        expect_direct("Reset with ADD requested",
                      16'h3210, 16'h0602, RESET_EIP, 1'b0);
        direct_reset = 1'b0;

        issue_direct(8'hB8, 16'h8000, 2'd3);
        expect_direct("MOV negative operand",
                      16'h8000, 16'h0602, 32'h0000_FFF3, 1'b0);

        issue_direct(8'h2D, 16'h0001, 2'd3);
        expect_direct("SUB signed overflow without unsigned borrow",
                      16'h7FFF, 16'h0E16, 32'h0000_FFF6, 1'b0);

        issue_direct(8'hB8, 16'h1234, 2'd3);
        expect_direct("MOV preserves previously set FLAGS",
                      16'h1234, 16'h0E16, 32'h0000_FFF9, 1'b0);

        direct_done = 1'b1;
        direct_request = 1'b0;
    end

    initial begin
        expect_autonomous("Reset", 16'h0000, 16'h0002, RESET_EIP, 1'b0, 1'b0);
        auto_reset = 1'b0;

        repeat (3)
            expect_autonomous("Fetch MOV", 16'h0000, 16'h0002,
                              RESET_EIP, 1'b0, 1'b0);
        expect_autonomous("Commit MOV", 16'h7FFF, 16'h0002,
                          32'h0000_FFF3, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Fetch first ADD", 16'h7FFF, 16'h0002,
                              32'h0000_FFF3, 1'b0, 1'b0);
        expect_autonomous("Commit first ADD", 16'h8000, 16'h0896,
                          32'h0000_FFF6, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Fetch second ADD", 16'h8000, 16'h0896,
                              32'h0000_FFF6, 1'b0, 1'b0);
        expect_autonomous("Commit second ADD", 16'h0000, 16'h0847,
                          32'h0000_FFF9, 1'b1, 1'b0);

        repeat (3)
            expect_autonomous("Fetch SUB", 16'h0000, 16'h0847,
                              32'h0000_FFF9, 1'b0, 1'b0);
        expect_autonomous("Commit SUB", 16'hFFFF, 16'h0097,
                          32'h0000_FFFC, 1'b1, 1'b0);

        expect_autonomous("Fetch HLT", 16'hFFFF, 16'h0097,
                          32'h0000_FFFC, 1'b0, 1'b0);
        expect_autonomous("Commit HLT", 16'hFFFF, 16'h0097,
                          32'h0000_FFFD, 1'b1, 1'b1);

        repeat (4)
            expect_autonomous("Hold halted", 16'hFFFF, 16'h0097,
                              32'h0000_FFFD, 1'b0, 1'b1);

        if (auto_commits != 5)
            $fatal(1, "Expected five autonomous commits, got %0d", auto_commits);

        auto_done = 1'b1;
    end

    initial begin
        wait (direct_done && auto_done);
        $display("R3-008 PASS (direct FLAGS checks and five autonomous commits)");
        $finish;
    end
endmodule