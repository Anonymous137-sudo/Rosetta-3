`timescale 1ns/1ps

module x86_reset_state_tb;
    logic clk = 1'b0;
    logic reset = 1'b1;
    wire [15:0] cs_selector;
    wire [31:0] cs_base;
    wire [31:0] eip;
    wire [31:0] fetch_physical_address;

    x86_reset_state dut (
        .clk(clk),
        .reset(reset),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .eip(eip),
        .fetch_physical_address(fetch_physical_address)
    );

    always #5 clk = ~clk;

    task automatic check_reset_state(input string phase);
        if (cs_selector !== 16'hF000)
            $fatal(1, "%s: CS selector expected F000, got %04h",
                   phase, cs_selector);

        if (cs_base !== 32'hFFFF_0000)
            $fatal(1, "%s: CS base expected FFFF0000, got %08h",
                   phase, cs_base);

        if (eip !== 32'h0000_FFF0)
            $fatal(1, "%s: EIP expected 0000FFF0, got %08h",
                   phase, eip);

        if (fetch_physical_address !== 32'hFFFF_FFF0)
            $fatal(1, "%s: fetch address expected FFFFFFF0, got %08h",
                   phase, fetch_physical_address);
    endtask

    initial begin
        @(negedge clk);
        check_reset_state("Initial reset");

        reset = 1'b0;
        @(negedge clk);
        check_reset_state("Reset deasserted");

        reset = 1'b1;
        @(negedge clk);
        check_reset_state("Reset reasserted");

        $display("R3-001 PASS (reset fetch address = 0x%08h)",
                 fetch_physical_address);
        $finish;
    end
endmodule
