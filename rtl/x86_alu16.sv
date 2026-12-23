module x86_alu16 (
    input  logic [15:0] lhs,
    input  logic [15:0] rhs,
    input  logic        subtract,
    output logic [15:0] result,
    output logic [15:0] arithmetic_flags
);

    logic [16:0] extended_result;

    always_comb begin
        if (subtract)
            extended_result = {1'b0, lhs} - {1'b0, rhs};
        else
            extended_result = {1'b0, lhs} + {1'b0, rhs};

        result = extended_result[15:0];

        arithmetic_flags = 16'h0000;
        arithmetic_flags[0] = extended_result[16];          // CF: carry or borrow
        arithmetic_flags[2] = ~^result[7:0];                // PF: even low-byte parity
        arithmetic_flags[4] = lhs[4] ^ rhs[4] ^ result[4];  // AF: carry or borrow at bit 4
        arithmetic_flags[6] = (result == 16'h0000);         // ZF
        arithmetic_flags[7] = result[15];                  // SF

        if (subtract)
            arithmetic_flags[11] = (lhs[15] ^ rhs[15]) & (lhs[15] ^ result[15]);
        else
            arithmetic_flags[11] = ~(lhs[15] ^ rhs[15]) & (lhs[15] ^ result[15]);
    end

endmodule
