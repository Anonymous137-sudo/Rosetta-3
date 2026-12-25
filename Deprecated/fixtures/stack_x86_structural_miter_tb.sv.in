`timescale 1ns/1ps

module x86_structural_miter_tb;

    logic clk = 1'b0;
    logic reset = 1'b1;

    logic request_ready = 1'b0;

    logic response_valid = 1'b0;
    logic [15:0] response_data = 16'd0;
    logic response_fault = 1'b0;

    logic [31:0] random_state = 32'hA39C_50D7;

    wire req_valid [0:1];
    wire [31:0] req_address [0:1];

    wire req_write [0:1];
    wire [15:0] req_wdata [0:1];
    wire [1:0] req_be [0:1];

    wire [63:0] rax [0:1];
    wire [63:0] rcx [0:1];
    wire [63:0] rdx [0:1];
    wire [63:0] rbx [0:1];
    wire [63:0] rsp [0:1];
    wire [63:0] rbp [0:1];
    wire [63:0] rsi [0:1];
    wire [63:0] rdi [0:1];

    wire [15:0] flags [0:1];
    wire [31:0] eip [0:1];

    wire [15:0] cs [0:1];
    wire [31:0] cs_base [0:1];

    wire [15:0] ds [0:1];
    wire [31:0] ds_base [0:1];

    wire [15:0] ssl [0:1], dsl [0:1], ss [0:1];
    wire [31:0] ssb [0:1];
    wire [31:0] fetch [0:1];

    wire commit [0:1];
    wire halted [0:1];
    wire unsupported [0:1];

    wire [7:0] unsupported_byte [0:1];

    wire fetch_fault [0:1];
    wire data_fault [0:1];
    wire segment_fault [0:1];
    wire pending [0:1];

    int unsigned comparisons = 0;
    int unsigned commits = 0;

    always #5 clk = ~clk;

    // Both instances receive identical stimulus.

`define R3_PORTS(I) \
    .clk(clk), \
    .reset(reset), \
    .mem_req_valid(req_valid[I]), \
    .mem_req_ready(request_ready), \
    .mem_req_address(req_address[I]), \
    .mem_req_write(req_write[I]), \
    .mem_req_wdata(req_wdata[I]), \
    .mem_req_be(req_be[I]), \
    .mem_rsp_valid(response_valid), \
    .mem_rsp_rdata(response_data), \
    .mem_rsp_fault(response_fault), \
    .rax(rax[I]), \
    .rcx(rcx[I]), \
    .rdx(rdx[I]), \
    .rbx(rbx[I]), \
    .rsp(rsp[I]), \
    .rbp(rbp[I]), \
    .rsi(rsi[I]), \
    .rdi(rdi[I]), \
    .flags(flags[I]), \
    .eip(eip[I]), \
    .cs_selector(cs[I]), \
    .cs_base(cs_base[I]), \
    .ds_selector(ds[I]), \
    .ds_limit(dsl[I]), .ss_selector(ss[I]), .ss_base(ssb[I]), .ss_limit(ssl[I]), \
    .ds_base(ds_base[I]), \
    .fetch_physical_address(fetch[I]), \
    .commit_pulse(commit[I]), \
    .halted(halted[I]), \
    .unsupported_instruction(unsupported[I]), \
    .unsupported_byte(unsupported_byte[I]), \
    .fetch_fault(fetch_fault[I]), \
    .data_fault(data_fault[I]), \
    .segment_fault(segment_fault[I]), \
    .transaction_pending(pending[I])

    x86_bus16_reference #(
        .GPR_RESET_VALUE(64'hFEDC_BA98_7654_3210),
        .FLAGS_RESET_VALUE(16'h0ED7),
        .DS_RESET_SELECTOR(16'h0010)
    ) reference_cpu (
        `R3_PORTS(0)
    );

    x86_bus16 #(
        .GPR_RESET_VALUE(64'hFEDC_BA98_7654_3210),
        .FLAGS_RESET_VALUE(16'h0ED7),
        .DS_RESET_SELECTOR(16'h0010)
    ) candidate_cpu (
        `R3_PORTS(1)
    );

`undef R3_PORTS

    task automatic compare_state;
        if ({
            req_valid[0],
            req_address[0],
            req_write[0],
            req_wdata[0],
            req_be[0]
        } !== {
            req_valid[1],
            req_address[1],
            req_write[1],
            req_wdata[1],
            req_be[1]
        })
            $fatal(1, "Bus mismatch at sample %0d", comparisons);

        if ({
            rax[0], rcx[0], rdx[0], rbx[0],
            rsp[0], rbp[0], rsi[0], rdi[0]
        } !== {
            rax[1], rcx[1], rdx[1], rbx[1],
            rsp[1], rbp[1], rsi[1], rdi[1]
        })
            $fatal(1, "GPR mismatch at sample %0d", comparisons);

        if ({
            flags[0], eip[0],
            cs[0], cs_base[0],
            ds[0], ds_base[0], dsl[0], ss[0], ssb[0], ssl[0], fetch[0]
        } !== {
            flags[1], eip[1],
            cs[1], cs_base[1],
            ds[1], ds_base[1], dsl[1], ss[1], ssb[1], ssl[1], fetch[1]
        })
            $fatal(
                1,
                "Architectural state mismatch at sample %0d",
                comparisons
            );

        if ({
            commit[0],
            halted[0],
            unsupported[0],
            unsupported_byte[0],
            fetch_fault[0],
            data_fault[0],
            segment_fault[0],
            pending[0]
        } !== {
            commit[1],
            halted[1],
            unsupported[1],
            unsupported_byte[1],
            fetch_fault[1],
            data_fault[1],
            segment_fault[1],
            pending[1]
        })
            $fatal(
                1,
                "Control state mismatch at sample %0d",
                comparisons
            );

        comparisons++;

        if (commit[0])
            commits++;
    endtask

    task automatic step;
        @(negedge clk);
        compare_state();
    endtask

    task automatic restart;
        reset = 1'b1;

        request_ready = 1'b0;
        response_valid = 1'b0;
        response_fault = 1'b0;

        step();

        reset = 1'b0;
        #1;
    endtask

    task automatic transaction(
        input logic [15:0] value,
        input logic fault,
        input int unsigned delay_cycles
    );
        if (!req_valid[0] || !req_valid[1])
            $fatal(1, "Missing expected request");

        request_ready = 1'b1;

        step();

        request_ready = 1'b0;

        repeat (delay_cycles)
            step();

        response_valid = 1'b1;
        response_data = value;
        response_fault = fault;

        step();

        response_valid = 1'b0;
        response_fault = 1'b0;

        #1;
    endtask

    task automatic fetch_instruction(
        input logic [7:0] opcode,
        input logic [15:0] immediate
    );
        transaction({8'd0, opcode}, 1'b0, 0);

        transaction(
            {8'd0, immediate[7:0]},
            1'b0,
            1
        );

        transaction(
            {8'd0, immediate[15:8]},
            1'b0,
            2
        );
    endtask

    initial begin
        restart();

        // All eight architectural destination indices.
        for (int index = 0; index < 8; index++) begin
            restart();

            fetch_instruction(
                8'hB8 + index[7:0],
                16'hCA00 + index[15:0]
            );

            step();

            if (!commit[0])
                $fatal(1, "Missing MOV commit");
        end

        // Successful load with a delayed response.
        restart();

        fetch_instruction(8'hA1, 16'h0201);

        transaction(16'hBEEF, 1'b0, 8);

        if (!commit[0] ||
            rax[0] !== 64'hFEDC_BA98_7654_BEEF)
            $fatal(1, "Load failed");

        // Successful store.
        fetch_instruction(8'hA3, 16'h0203);

        if (req_wdata[0] !== 16'hBEEF)
            $fatal(1, "Incorrect store value");

        transaction(16'd0, 1'b0, 5);

        if (!commit[0])
            $fatal(1, "Missing store commit");

        // Faulting load.
        restart();

        fetch_instruction(8'hA1, 16'h0201);

        transaction(16'hFFFF, 1'b1, 3);

        if (!data_fault[0] || commit[0])
            $fatal(1, "Incorrect data fault");

        // Faulting store.
        restart();

        fetch_instruction(8'hA3, 16'h0203);

        transaction(16'd0, 1'b1, 4);

        if (!data_fault[0] || commit[0])
            $fatal(1, "Incorrect store fault");

        // Outstanding store cancelled by reset.
        restart();

        fetch_instruction(8'hA3, 16'h0203);

        request_ready = 1'b1;

        step();

        request_ready = 1'b0;
        reset = 1'b1;
        response_valid = 1'b1;

        step();

        if (commit[0] || pending[0])
            $fatal(1, "Reset cancellation failed");

        // Deterministic randomized bus stimulus.
        restart();

        repeat (100000) begin
            random_state = {
                random_state[30:0],
                random_state[31] ^
                random_state[21] ^
                random_state[1] ^
                random_state[0]
            };

            reset =
                random_state[7:0] == 8'h00 ||
                halted[0] ||
                unsupported[0] ||
                fetch_fault[0] ||
                data_fault[0] ||
                segment_fault[0];

            request_ready = random_state[8];

            response_valid =
                pending[0] && random_state[9];

            response_fault =
                random_state[15:10] == 6'd0;

            response_data = random_state[31:16];
            // Only compare common ISA behavior. Filter new opcodes at opcode fetch,
            // without filtering displacement, immediate or operand values.
            if (candidate_cpu.byte_count == 0 && pending[1] &&
                response_data[7:4] == 4'h5)
                response_data[7:0] = 8'h90;

            step();
        end

        if (commits < 10)
            $fatal(1, "Insufficient retirement coverage");

        $display(
            "R3-010B MITER PASS comparisons=%0d commits=%0d",
            comparisons,
            commits
        );

        $finish;
    end

    initial begin
        #2000000;

        $fatal(1, "R3-010B equivalence timeout");
    end

endmodule
