module x86_execute16 #(
    parameter logic [63:0] GPR_RESET_VALUE = 64'h0000_0000_0000_0000,
    parameter logic [15:0] FLAGS_RESET_VALUE = 16'h0002
) (
    input  logic              clk,
    input  logic              reset,
    input  logic              execute_request,
    input  logic [23:0]       instruction_bytes,
    input  logic [1:0]        byte_count,
    output wire  [63:0]       rax,
    output logic [31:0]       eip,
    output logic [15:0]       cs_selector,
    output logic [31:0]       cs_base,
    output wire  [31:0]       fetch_physical_address,
    output logic              halted,
    output logic [7:0][63:0]  gpr,
    output logic [15:0]       flags
);

    import x86_alu16_pkg::*;

    localparam logic [15:0] ARITHMETIC_FLAGS_MASK = 16'h08D5;
    localparam logic [15:0] LOGICAL_FLAGS_MASK    = 16'h08C5;

    logic        decoded;
    logic        is_mov_r16_imm16;
    logic        is_hlt;
    logic [1:0]  instruction_length;
    logic [15:0] immediate;
    logic [2:0]  destination_register;
    logic [15:0] alu_result;
    logic [15:0] alu_flags;
    alu_operation_t operation;

    wire arithmetic = (operation == ALU_ADD || operation == ALU_SUB);
    wire [15:0] flags_write_mask =
        arithmetic ? ARITHMETIC_FLAGS_MASK : LOGICAL_FLAGS_MASK;

    x86_decode16_operation decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .is_mov_r16_imm16(is_mov_r16_imm16),
        .is_hlt(is_hlt),
        .need_more_bytes(),
        .unsupported_opcode(),
        .instruction_length(instruction_length),
        .immediate(immediate),
        .destination_register(destination_register),
        .operation(operation)
    );

    x86_alu16 alu (
        .lhs(gpr[0][15:0]),
        .rhs(immediate),
        .operation(operation),
        .result(alu_result),
        .result_flags(alu_flags)
    );

    always_ff @(posedge clk) begin
        if (reset) begin
            gpr         <= {8{GPR_RESET_VALUE}};
            flags       <= FLAGS_RESET_VALUE;
            eip         <= 32'h0000_FFF0;
            cs_selector <= 16'hF000;
            cs_base     <= 32'hFFFF_0000;
            halted      <= 1'b0;
        end else if (execute_request && decoded && !halted) begin
            eip <= eip + {30'b0, instruction_length};

            if (is_mov_r16_imm16) begin
                gpr[destination_register][15:0] <= immediate;
            end else if (operation != ALU_NONE) begin
                if (operation != ALU_TEST)
                    gpr[0][15:0] <= alu_result;

                flags <= (flags & ~flags_write_mask) |
                         (alu_flags & flags_write_mask);
            end else if (is_hlt) begin
                halted <= 1'b1;
            end
        end
    end

    assign rax = gpr[0];
    assign fetch_physical_address = cs_base + eip;

endmodule
