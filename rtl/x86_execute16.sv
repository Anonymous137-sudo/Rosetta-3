 module x86_execute16 #(
    parameter logic [63:0] GPR_RESET_VALUE = 64'h0000_0000_0000_0000
) (
    input  logic               clk,
    input  logic               reset,
    input  logic               execute_request,
    input  logic [23:0]        instruction_bytes,
    input  logic [1:0]         byte_count,
    output wire  [63:0]        rax,
    output logic [31:0]        eip,
    output logic [15:0]        cs_selector,
    output logic [31:0]        cs_base,
    output wire  [31:0]        fetch_physical_address,
    output logic               halted,
    output logic [7:0][63:0]   gpr
);

    logic        decoded;
    logic        is_mov_r16_imm16;
    logic        is_hlt;
    logic [1:0]  instruction_length;
    logic [15:0] immediate;
    logic [2:0]  destination_register;

    x86_decode16 decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .is_mov_r16_imm16(is_mov_r16_imm16),
        .is_hlt(is_hlt),
        .need_more_bytes(),
        .unsupported_opcode(),
        .instruction_length(instruction_length),
        .immediate(immediate),
        .destination_register(destination_register)
    );

    always_ff @(posedge clk) begin
        if (reset) begin
            gpr         <= {8{GPR_RESET_VALUE}};
            eip         <= 32'h0000_FFF0;
            cs_selector <= 16'hF000;
            cs_base     <= 32'hFFFF_0000;
            halted      <= 1'b0;
        end else if (execute_request && decoded && !halted) begin
            eip <= eip + {30'b0, instruction_length};

            if (is_mov_r16_imm16)
                gpr[destination_register][15:0] <= immediate;

            if (is_hlt)
                halted <= 1'b1;
        end
    end

    assign rax = gpr[0];
    assign fetch_physical_address = cs_base + eip;

endmodule
