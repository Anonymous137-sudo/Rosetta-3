 `timescale 1ns/1ps

module x86_sequencer16_tb;
    localparam logic [31:0] RESET_EIP = 32'h0000_FFF0;
    localparam logic [31:0] MOV_EIP   = 32'h0000_FFF3;
    localparam logic [31:0] HLT_EIP   = 32'h0000_FFF4;
    localparam logic [63:0] MOV_RAX   = 64'h0000_0000_0000_1234;

    logic clk = 1'b0;
    logic reset = 1'b1;
    int unsigned commit_count = 0;

    wire [63:0] rax, nop_rax;
    wire [31:0] eip, nop_eip;
    wire [15:0] cs_selector;
    wire [31:0] cs_base, fetch_address;
    wire        commit, halted, unsupported, fetch_fault;
    wire        nop_commit, nop_halted, nop_unsupported, nop_fetch_fault;
    wire [7:0]  nop_unsupported_byte;

    x86_sequencer16 dut (
        .clk(clk),
        .reset(reset),
        .rax(rax),
        .eip(eip),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .fetch_physical_address(fetch_address),
        .commit_pulse(commit),
        .unsupported_instruction(unsupported),
        .unsupported_byte(),
        .fetch_fault(fetch_fault),
        .halted(halted),
        .flags()
    );

    x86_sequencer16 #(.ROM_FILE("unsupported_rom.hex")) nop_core (
        .clk(clk),
        .reset(reset),
        .rax(nop_rax),
        .eip(nop_eip),
        .cs_selector(),
        .cs_base(),
        .fetch_physical_address(),
        .commit_pulse(nop_commit),
        .unsupported_instruction(nop_unsupported),
        .unsupported_byte(nop_unsupported_byte),
        .fetch_fault(nop_fetch_fault),
        .halted(nop_halted),
        .flags()
    );

    always #5 clk = ~clk;

    task automatic expect_cycle(
        input string       phase,
        input logic [63:0] expected_rax,
        input logic [31:0] expected_eip,
        input logic        expected_commit,
        input logic        expected_halted,
        input logic        expected_nop_unsupported
    );
        @(negedge clk);

        if (rax !== expected_rax || eip !== expected_eip ||
            fetch_address !== (32'hFFFF_0000 + expected_eip) ||
            cs_selector !== 16'hF000 || cs_base !== 32'hFFFF_0000)
            $fatal(1, "%s: RAX=%016h EIP=%08h fetch=%08h CS=%04h base=%08h",
                   phase, rax, eip, fetch_address, cs_selector, cs_base);

        if (commit !== expected_commit || halted !== expected_halted ||
            unsupported !== 1'b0 || fetch_fault !== 1'b0)
            $fatal(1, "%s: commit=%b halted=%b unsupported=%b fetch_fault=%b",
                   phase, commit, halted, unsupported, fetch_fault);

        if (expected_halted && dut.byte_count !== 2'd0)
            $fatal(1, "%s: instruction buffer is occupied while halted", phase);

        if (nop_rax !== 64'd0 || nop_eip !== RESET_EIP ||
            nop_commit !== 1'b0 || nop_halted !== 1'b0 ||
            nop_fetch_fault !== 1'b0 ||
            nop_unsupported !== expected_nop_unsupported ||
            nop_unsupported_byte !== (expected_nop_unsupported ? 8'h90 : 8'h00))
            $fatal(1, "%s: NOP core RAX=%016h EIP=%08h commit=%b halted=%b unsupported=%b byte=%02h fault=%b",
                   phase, nop_rax, nop_eip, nop_commit, nop_halted,
                   nop_unsupported, nop_unsupported_byte, nop_fetch_fault);

        if (commit)
            commit_count++;
    endtask

    task automatic verify_boot(input string boot_name);
        commit_count = 0;
        reset = 1'b0;

        expect_cycle("Acquire B8", 64'd0, RESET_EIP, 1'b0, 1'b0, 1'b0);
        expect_cycle("Acquire 34", 64'd0, RESET_EIP, 1'b0, 1'b0, 1'b1);
        expect_cycle("Acquire 12", 64'd0, RESET_EIP, 1'b0, 1'b0, 1'b1);
        expect_cycle("Commit MOV", MOV_RAX, MOV_EIP, 1'b1, 1'b0, 1'b1);
        expect_cycle("Acquire F4", MOV_RAX, MOV_EIP, 1'b0, 1'b0, 1'b1);
        expect_cycle("Commit HLT", MOV_RAX, HLT_EIP, 1'b1, 1'b1, 1'b1);

        repeat (3)
            expect_cycle("Hold halted", MOV_RAX, HLT_EIP, 1'b0, 1'b1, 1'b1);

        if (commit_count != 2)
            $fatal(1, "%s: expected two commits, got %0d", boot_name, commit_count);
    endtask

    initial begin
        expect_cycle("Initial reset", 64'd0, RESET_EIP, 1'b0, 1'b0, 1'b0);
        verify_boot("Initial boot");

        reset = 1'b1;
        expect_cycle("Reset recovery", 64'd0, RESET_EIP, 1'b0, 1'b0, 1'b0);
        verify_boot("Boot after reset");

        $display("R3-006 PASS (one MOV and one HLT per boot, independent NOP rejection)");
        $finish;
    end
endmodule
