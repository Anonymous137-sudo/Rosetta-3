`timescale 1ns/1ps

module x86_integer16_tb;

    import x86_integer16_pkg::*;

    logic enable;

    logic [4:0] operation_bits;

    integer_operation_t operation;

    logic [15:0] lhs;
    logic [15:0] rhs;

    logic [15:0] ax;
    logic [15:0] dx;

    logic [15:0] flags_in;
    logic [7:0] shift_count;

    wire [15:0] result;
    wire [15:0] result_high;
    wire [15:0] flags_out;

    wire divide_error;

    logic [15:0] expected_result;
    logic [15:0] expected_high;
    logic [15:0] expected_flags;

    logic expected_error;

    integer fd;
    integer rc;

    int unsigned vectors;
    int unsigned errors_seen;

    assign operation =
        integer_operation_t'(operation_bits);

    x86_integer16 dut (
        .enable(enable),
        .operation(operation),

        .lhs(lhs),
        .rhs(rhs),

        .ax(ax),
        .dx(dx),

        .flags_in(flags_in),
        .shift_count(shift_count),

        .result(result),
        .result_high(result_high),

        .flags_out(flags_out),

        .divide_error(divide_error)
    );

    initial begin

        vectors = 0;
        errors_seen = 0;

        fd = $fopen("integer.vec", "r");

        if (fd == 32'sd0)
            $fatal(1, "Cannot open integer.vec");

        while (!$feof(fd)) begin

            rc = $fscanf(
                fd,
                "%h %h %h %h %h %h %h %h %h %h %h %h",
                enable,
                operation_bits,
                lhs,
                rhs,
                ax,
                dx,
                flags_in,
                shift_count,
                expected_result,
                expected_high,
                expected_flags,
                expected_error
            );

            if (rc == 12) begin

                #1;

                if (
                    result !== expected_result ||
                    result_high !== expected_high ||
                    flags_out !== expected_flags ||
                    divide_error !== expected_error
                ) begin

                    $display(
                        "R3-014 INTEGER FAILURE vector=%0d",
                        vectors
                    );

                    $display(
                        "enable=%b op=%0d lhs=%h rhs=%h",
                        enable,
                        operation_bits,
                        lhs,
                        rhs
                    );

                    $display(
                        "ax=%h dx=%h flags=%h count=%0d",
                        ax,
                        dx,
                        flags_in,
                        shift_count
                    );

                    $display(
                        "Expected result=%h high=%h flags=%h error=%b",
                        expected_result,
                        expected_high,
                        expected_flags,
                        expected_error
                    );

                    $display(
                        "Actual result=%h high=%h flags=%h error=%b",
                        result,
                        result_high,
                        flags_out,
                        divide_error
                    );

                    $fatal(1, "Integer oracle mismatch");

                end

                vectors++;

                if (divide_error)
                    errors_seen++;

            end else if (!$feof(fd)) begin

                $fatal(
                    1,
                    "Malformed vector after %0d tests rc=%0d",
                    vectors,
                    rc
                );

            end

        end

        $fclose(fd);

        if (vectors == 0)
            $fatal(1, "No validation vectors");

        $display(
            "R3-014 INTEGER UNIT PASS vectors=%0d divide_errors=%0d",
            vectors,
            errors_seen
        );

        $finish;

    end

endmodule