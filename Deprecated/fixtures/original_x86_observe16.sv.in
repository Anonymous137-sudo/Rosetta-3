module x86_observe16 (
    input  logic        clk,
    input  logic        reset,

    output wire [63:0]  rax,
    output wire [63:0]  rcx,
    output wire [63:0]  rdx,
    output wire [63:0]  rbx,
    output wire [63:0]  rsp,
    output wire [63:0]  rbp,
    output wire [63:0]  rsi,
    output wire [63:0]  rdi,

    output wire [15:0]  flags,
    output wire [31:0]  eip,
    output wire [15:0]  cs_selector,
    output wire [31:0]  cs_base,
    output wire [31:0]  fetch_physical_address,

    output wire         commit_pulse,
    output wire         halted,
    output wire         unsupported_instruction,
    output wire [7:0]   unsupported_byte,
    output wire         fetch_fault
);

    x86_sequencer16 #(
        .ROM_FILE("firmware.hex")
    ) core (
        .clk(clk),
        .reset(reset),
        .rax(rax),
        .eip(eip),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .fetch_physical_address(fetch_physical_address),
        .commit_pulse(commit_pulse),
        .unsupported_instruction(unsupported_instruction),
        .unsupported_byte(unsupported_byte),
        .fetch_fault(fetch_fault),
        .halted(halted),
        .flags(flags)
    );

    assign rcx = core.execution.gpr[1];
    assign rdx = core.execution.gpr[2];
    assign rbx = core.execution.gpr[3];
    assign rsp = core.execution.gpr[4];
    assign rbp = core.execution.gpr[5];
    assign rsi = core.execution.gpr[6];
    assign rdi = core.execution.gpr[7];

endmodule
