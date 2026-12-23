package x86_alu16_pkg;
    typedef enum logic [2:0] {
        ALU_NONE,
        ALU_ADD,
        ALU_SUB,
        ALU_AND,
        ALU_OR,
        ALU_XOR,
        ALU_TEST
    } alu_operation_t;
endpackage

module x86_alu16 (
    input  logic [15:0]                   lhs,
    input  logic [15:0]                   rhs,
    input  x86_alu16_pkg::alu_operation_t operation,
    output logic [15:0]                   result,
    output logic [15:0]                   result_flags
);

    import x86_alu16_pkg::*;

    logic [16:0] extended_result;

    always_comb begin
        case (operation)
            ALU_ADD:          extended_result = {1'b0, lhs} + {1'b0, rhs};
            ALU_SUB:          extended_result = {1'b0, lhs} - {1'b0, rhs};
            ALU_AND, ALU_TEST: extended_result = {1'b0, (lhs & rhs)};
            ALU_OR:           extended_result = {1'b0, (lhs | rhs)};
            ALU_XOR:          extended_result = {1'b0, (lhs ^ rhs)};
            default:          extended_result = 17'd0;
        endcase

        result = extended_result[15:0];

        result_flags = 16'h0000;
        result_flags[2] = ~^result[7:0];         // PF
        result_flags[6] = (result == 16'h0000);  // ZF
        result_flags[7] = result[15];           // SF

        if (operation == ALU_ADD || operation == ALU_SUB) begin
            result_flags[0] = extended_result[16];          // CF
            result_flags[4] = lhs[4] ^ rhs[4] ^ result[4];   // AF

            if (operation == ALU_SUB)
                result_flags[11] = (lhs[15] ^ rhs[15]) & (lhs[15] ^ result[15]);
            else
                result_flags[11] = ~(lhs[15] ^ rhs[15]) & (lhs[15] ^ result[15]);
        end
    end

endmodule
