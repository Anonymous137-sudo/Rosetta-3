module x86_integer16 (
    input  logic enable,

    input  x86_integer16_pkg::integer_operation_t operation,

    input  logic [15:0] lhs,
    input  logic [15:0] rhs,

    input  logic [15:0] ax,
    input  logic [15:0] dx,

    input  logic [15:0] flags_in,
    input  logic [7:0] shift_count,

    output logic [15:0] result,
    output logic [15:0] result_high,

    output logic [15:0] flags_out,

    output logic divide_error
);

    import x86_integer16_pkg::*;

    logic [16:0] extended_result;

    logic [15:0] arithmetic_a;
    logic [15:0] arithmetic_b;

    logic carry_input;
    logic subtract_operation;
    logic preserve_carry;

    logic [31:0] unsigned_product;
    logic signed [31:0] signed_product;

    logic [31:0] unsigned_dividend;
    logic [31:0] unsigned_divisor;
    logic [31:0] unsigned_quotient;
    logic [31:0] unsigned_remainder;

    logic signed [32:0] signed_dividend;
    logic signed [32:0] signed_divisor;
    logic signed [32:0] signed_quotient;
    logic signed [32:0] signed_remainder;

    logic [4:0] masked_count;
    logic [4:0] rotation_count;

    logic [16:0] carry_ring;
    logic [16:0] rotated_ring;

    logic [15:0] shifted_value;

    logic [31:0] shift_left_wide;
    logic [31:0] shift_right_wide;
    logic signed [31:0] shift_signed_wide;

    logic multiply_overflow;

    always_comb begin

        result = lhs;
        result_high = dx;

        flags_out = flags_in;

        divide_error = 1'b0;

        extended_result = 17'd0;

        arithmetic_a = lhs;
        arithmetic_b = rhs;

        carry_input = 1'b0;
        subtract_operation = 1'b0;
        preserve_carry = 1'b0;

        unsigned_product = 32'd0;
        signed_product = 32'sd0;

        unsigned_dividend = 32'd0;
        unsigned_divisor = 32'd0;
        unsigned_quotient = 32'd0;
        unsigned_remainder = 32'd0;

        signed_dividend = 33'sd0;
        signed_divisor = 33'sd0;
        signed_quotient = 33'sd0;
        signed_remainder = 33'sd0;

        masked_count = shift_count[4:0];

        rotation_count = 5'd0;

        carry_ring = 17'd0;
        rotated_ring = 17'd0;

        shifted_value = 16'd0;

        shift_left_wide = 32'd0;
        shift_right_wide = 32'd0;
        shift_signed_wide = 32'sd0;

        multiply_overflow = 1'b0;

        if (enable) begin

            case (operation)

                INT_ADD,
                INT_ADC,
                INT_SUB,
                INT_SBB,
                INT_CMP,
                INT_INC,
                INT_DEC,
                INT_NEG: begin

                    case (operation)

                        INT_ADC:
                            carry_input =
                                flags_in[FLAG_CF];

                        INT_SUB,
                        INT_CMP:
                            subtract_operation = 1'b1;

                        INT_SBB: begin
                            subtract_operation = 1'b1;
                            carry_input =
                                flags_in[FLAG_CF];
                        end

                        INT_INC: begin
                            arithmetic_b = 16'd1;
                            preserve_carry = 1'b1;
                        end

                        INT_DEC: begin
                            arithmetic_b = 16'd1;
                            subtract_operation = 1'b1;
                            preserve_carry = 1'b1;
                        end

                        INT_NEG: begin
                            arithmetic_a = 16'd0;
                            arithmetic_b = lhs;
                            subtract_operation = 1'b1;
                        end

                        default: begin
                            carry_input = 1'b0;
                        end

                    endcase

                    if (subtract_operation) begin

                        extended_result =
                            {1'b0, arithmetic_a} -
                            {1'b0, arithmetic_b} -
                            {16'd0, carry_input};

                    end else begin

                        extended_result =
                            {1'b0, arithmetic_a} +
                            {1'b0, arithmetic_b} +
                            {16'd0, carry_input};

                    end

                    result = extended_result[15:0];

                    flags_out =
                        update_szp(flags_in, result);

                    if (!preserve_carry)
                        flags_out[FLAG_CF] =
                            extended_result[16];

                    flags_out[FLAG_AF] =
                        arithmetic_a[4] ^
                        arithmetic_b[4] ^
                        result[4];

                    if (subtract_operation) begin

                        flags_out[FLAG_OF] =
                            (arithmetic_a[15] ^
                             arithmetic_b[15]) &&
                            (arithmetic_a[15] ^
                             result[15]);

                    end else begin

                        flags_out[FLAG_OF] =
                            !(arithmetic_a[15] ^
                              arithmetic_b[15]) &&
                            (arithmetic_a[15] ^
                             result[15]);

                    end

                end

                INT_AND,
                INT_OR,
                INT_XOR,
                INT_TEST: begin

                    case (operation)

                        INT_OR:
                            result = lhs | rhs;

                        INT_XOR:
                            result = lhs ^ rhs;

                        default:
                            result = lhs & rhs;

                    endcase

                    flags_out =
                        update_szp(flags_in, result);

                    flags_out[FLAG_CF] = 1'b0;
                    flags_out[FLAG_OF] = 1'b0;

                    // AF is architecturally undefined.
                    // Model policy preserves its prior value.

                end

                INT_NOT: begin

                    result = ~lhs;

                    flags_out = flags_in;

                end

                INT_MUL: begin

                    unsigned_product =
                        {16'd0, ax} *
                        {16'd0, lhs};

                    result =
                        unsigned_product[15:0];

                    result_high =
                        unsigned_product[31:16];

                    multiply_overflow =
                        unsigned_product[31:16] != 16'd0;

                    flags_out[FLAG_CF] =
                        multiply_overflow;

                    flags_out[FLAG_OF] =
                        multiply_overflow;

                end

                INT_IMUL: begin

                    signed_product =
                        $signed({{16{ax[15]}}, ax}) *
                        $signed({{16{lhs[15]}}, lhs});

                    result =
                        signed_product[15:0];

                    result_high =
                        signed_product[31:16];

                    multiply_overflow =
                        signed_product[31:16] !=
                        {16{signed_product[15]}};

                    flags_out[FLAG_CF] =
                        multiply_overflow;

                    flags_out[FLAG_OF] =
                        multiply_overflow;

                end

                INT_DIV: begin

                    result = ax;
                    result_high = dx;

                    unsigned_dividend = {dx, ax};
                    unsigned_divisor = {16'd0, lhs};

                    // For unsigned 32/16 division, DX >=
                    // divisor implies quotient overflow.

                    if (lhs == 16'd0 || dx >= lhs) begin

                        divide_error = 1'b1;

                    end else begin

                        unsigned_quotient =
                            unsigned_dividend /
                            unsigned_divisor;

                        unsigned_remainder =
                            unsigned_dividend %
                            unsigned_divisor;

                        if (unsigned_quotient >
                            32'h0000_FFFF) begin

                            divide_error = 1'b1;

                        end else begin

                            result =
                                unsigned_quotient[15:0];

                            result_high =
                                unsigned_remainder[15:0];

                        end

                    end

                    // DIV flags are architecturally undefined.
                    // Model policy preserves all prior FLAGS.

                end

                INT_IDIV: begin

                    result = ax;
                    result_high = dx;

                    // A 33-bit signed intermediate also
                    // represents INT32_MIN divided by -1.

                    signed_dividend =
                        $signed({dx[15], dx, ax});

                    signed_divisor =
                        $signed({{17{lhs[15]}}, lhs});

                    if (lhs == 16'd0) begin

                        divide_error = 1'b1;

                    end else begin

                        signed_quotient =
                            signed_dividend /
                            signed_divisor;

                        signed_remainder =
                            signed_dividend %
                            signed_divisor;

                        if (
                            signed_quotient <
                                -33'sd32768 ||
                            signed_quotient >
                                33'sd32767
                        ) begin

                            divide_error = 1'b1;

                        end else begin

                            result =
                                signed_quotient[15:0];

                            result_high =
                                signed_remainder[15:0];

                        end

                    end

                    // IDIV flags are architecturally undefined.
                    // Model policy preserves all prior FLAGS.

                end

                INT_SHL,
                INT_SHR,
                INT_SAR: begin

                    if (masked_count != 0) begin

                        case (operation)

                            INT_SHL: begin

                                shift_left_wide =
                                    {16'd0, lhs}
                                    << masked_count;

                                shifted_value =
                                    shift_left_wide[15:0];

                            end

                            INT_SHR: begin

                                shift_right_wide =
                                    {16'd0, lhs}
                                    >> masked_count;

                                shifted_value =
                                    shift_right_wide[15:0];

                            end

                            default: begin

                                shift_signed_wide =
                                    $signed({
                                        {16{lhs[15]}},
                                        lhs
                                    }) >>> masked_count;

                                shifted_value =
                                    shift_signed_wide[15:0];

                            end

                        endcase

                        result = shifted_value;

                        flags_out =
                            update_szp(flags_in, result);

                        if (operation == INT_SHL) begin

                            if (masked_count < 5'd16)
                                flags_out[FLAG_CF] =
                                    shift_left_wide[16];

                        end else if (operation == INT_SHR) begin

                            if (masked_count < 5'd16)
                                flags_out[FLAG_CF] =
                                    lhs[
                                        masked_count[3:0] -
                                        4'd1
                                    ];

                        end else begin

                            if (masked_count >= 5'd16)
                                flags_out[FLAG_CF] =
                                    lhs[15];
                            else
                                flags_out[FLAG_CF] =
                                    lhs[
                                        masked_count[3:0] -
                                        4'd1
                                    ];

                        end

                        if (masked_count == 5'd1) begin

                            case (operation)

                                INT_SHL:
                                    flags_out[FLAG_OF] =
                                        result[15] ^
                                        flags_out[FLAG_CF];

                                INT_SHR:
                                    flags_out[FLAG_OF] =
                                        lhs[15];

                                default:
                                    flags_out[FLAG_OF] =
                                        1'b0;

                            endcase

                        end

                        // AF is undefined for nonzero shifts.
                        // OF is undefined for multi-bit shifts.
                        // Undefined flags retain prior values.

                    end

                end

                INT_ROL,
                INT_ROR: begin

                    rotation_count =
                        {1'b0, masked_count[3:0]};

                    if (masked_count != 0) begin

                        if (rotation_count != 0) begin

                            if (operation == INT_ROL) begin

                                result =
                                    (lhs << rotation_count) |
                                    (lhs >> (
                                        5'd16 -
                                        rotation_count
                                    ));

                            end else begin

                                result =
                                    (lhs >> rotation_count) |
                                    (lhs << (
                                        5'd16 -
                                        rotation_count
                                    ));

                            end

                        end

                        if (operation == INT_ROL)
                            flags_out[FLAG_CF] =
                                result[0];
                        else
                            flags_out[FLAG_CF] =
                                result[15];

                        if (masked_count == 5'd1) begin

                            if (operation == INT_ROL)
                                flags_out[FLAG_OF] =
                                    result[15] ^
                                    flags_out[FLAG_CF];
                            else
                                flags_out[FLAG_OF] =
                                    result[15] ^
                                    result[14];

                        end

                    end

                end

                INT_RCL,
                INT_RCR: begin

                    // Masked count is at most 31, so one
                    // subtraction implements modulo 17.

                    rotation_count =
                        masked_count >= 5'd17
                        ? masked_count - 5'd17
                        : masked_count;

                    carry_ring = {
                        flags_in[FLAG_CF],
                        lhs
                    };

                    if (rotation_count != 0) begin

                        if (operation == INT_RCL) begin

                            rotated_ring =
                                (carry_ring << rotation_count) |
                                (carry_ring >> (
                                    5'd17 -
                                    rotation_count
                                ));

                        end else begin

                            rotated_ring =
                                (carry_ring >> rotation_count) |
                                (carry_ring << (
                                    5'd17 -
                                    rotation_count
                                ));

                        end

                        result = rotated_ring[15:0];

                        flags_out[FLAG_CF] =
                            rotated_ring[16];

                        if (masked_count == 5'd1) begin

                            if (operation == INT_RCL)
                                flags_out[FLAG_OF] =
                                    result[15] ^
                                    flags_out[FLAG_CF];
                            else
                                flags_out[FLAG_OF] =
                                    result[15] ^
                                    result[14];

                        end

                    end

                end

                default: begin

                    result = lhs;
                    result_high = dx;
                    flags_out = flags_in;

                end

            endcase

        end

    end

endmodule