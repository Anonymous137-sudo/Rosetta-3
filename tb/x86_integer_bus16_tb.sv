`timescale 1ns/1ps

module x86_integer_bus16_tb;

    localparam logic [7:0][63:0] SEED = {
        64'hD777_7777_0000_0003,
        64'hD666_6666_0000_0020,
        64'hD555_5555_0000_0100,
        64'hD444_4444_0000_0400,
        64'hD333_3333_0000_0010,
        64'hD222_2222_0000_0000,
        64'hD111_1111_0000_0001,
        64'hD000_0000_0000_0006
    };

    logic clk = 0;
    logic reset = 1;

    logic ready = 0;
    logic valid = 0;
    logic fault = 0;

    logic [15:0] data = 0;

    wire request;
    wire wr;

    wire [31:0] addr;
    wire [15:0] wdata;
    wire [1:0] be;

    wire [7:0][63:0] g;

    wire [15:0] flags;
    wire [31:0] ip;
    wire [31:0] fetch;

    wire [15:0] cs, ds, ss;
    wire [31:0] csb, dsb, ssb;

    wire [15:0] dsl, ssl;

    wire commit;
    wire halt;
    wire bad;
    wire ff;
    wire df;
    wire sf;
    wire de;
    wire pending;

    wire [7:0] bad_byte;

    logic [7:0][63:0] expected;

    logic [15:0] expected_flags;
    logic [31:0] expected_ip;

    int unsigned checks;
    int unsigned commits;

    x86_bus16 #(
        .GPR_RESET_BANK(SEED),
        .FLAGS_RESET_VALUE(16'h0003),
        .DS_RESET_SELECTOR(16'h1000),
        .SS_RESET_SELECTOR(16'h3000)
    ) dut (
        .clk(clk),
        .reset(reset),

        .mem_req_valid(request),
        .mem_req_ready(ready),

        .mem_req_address(addr),
        .mem_req_write(wr),
        .mem_req_wdata(wdata),
        .mem_req_be(be),

        .mem_rsp_valid(valid),
        .mem_rsp_rdata(data),
        .mem_rsp_fault(fault),

        .rax(g[0]),
        .rcx(g[1]),
        .rdx(g[2]),
        .rbx(g[3]),
        .rsp(g[4]),
        .rbp(g[5]),
        .rsi(g[6]),
        .rdi(g[7]),

        .flags(flags),
        .eip(ip),

        .cs_selector(cs),
        .cs_base(csb),

        .ds_selector(ds),
        .ds_base(dsb),
        .ds_limit(dsl),

        .ss_selector(ss),
        .ss_base(ssb),
        .ss_limit(ssl),

        .fetch_physical_address(fetch),

        .commit_pulse(commit),
        .halted(halt),

        .unsupported_instruction(bad),
        .unsupported_byte(bad_byte),

        .fetch_fault(ff),
        .data_fault(df),
        .segment_fault(sf),
        .divide_error(de),

        .irq_request(1'b0), .irq_vector(8'd0), .nmi_request(1'b0),
        .irq_ack(), .nmi_ack(), .nmi_blocked(), .nmi_pending(),
        .interrupt_shadow(), .idtr_base(), .idtr_limit(),
        .event_kind(), .selected_vector(), .origin_ip(), .saved_ip(),
        .delivery_state(), .entry_complete(), .iret_complete(),
        .delivery_failure(), .failure_reason(),
        .transaction_pending(pending)
    );

    task automatic tick(
        input logic expected_commit
    );

        #2;
        clk = 1;

        #2;
        clk = 0;

        #2;

        if (g !== expected) begin

            for (int i = 0; i < 8; i++) begin

                if (g[i] !== expected[i])
                    $display(
                        "GPR[%0d] expected=%h actual=%h",
                        i,
                        expected[i],
                        g[i]
                    );

            end

            $fatal(1, "Register integrity failure");

        end

        if (
            flags !== expected_flags ||
            ip !== expected_ip ||
            commit !== expected_commit
        )
            $fatal(
                1,
                "State mismatch IP=%h/%h FLAGS=%h/%h COMMIT=%b/%b",
                ip,
                expected_ip,
                flags,
                expected_flags,
                commit,
                expected_commit
            );

        if (
            cs !== 16'hF000 ||
            csb !== 32'hFFFF0000 ||
            ds !== 16'h1000 ||
            dsb !== 32'h00010000 ||
            ss !== 16'h3000 ||
            ssb !== 32'h00030000 ||
            dsl !== 16'hFFFF ||
            ssl !== 16'hFFFF
        )
            $fatal(1, "Segment state corruption");

        if (fetch !== 32'hFFFF0000 + expected_ip)
            $fatal(1, "Physical fetch mismatch");

        if (commit)
            commits++;

        checks++;

    endtask

    task automatic restart;

        reset = 1;
        ready = 0;

        // Exercise reset priority against a response.

        valid = 1;
        fault = 0;
        data = 16'hDEAD;

        expected = SEED;
        expected_flags = 16'h0003;
        expected_ip = 32'hFFF0;

        commits = 0;

        tick(0);

        if (
            pending ||
            request ||
            halt ||
            bad ||
            ff ||
            df ||
            sf ||
            de ||
            dut.rmw_pending
        )
            $fatal(1, "Reset recovery failure");

        reset = 0;
        valid = 0;

        #1;

    endtask

    task automatic begin_transaction(
        input logic [31:0] address,
        input logic write_request,
        input logic [1:0] mask,
        input logic [15:0] payload
    );

        repeat (2) begin

            #1;

            if (
                !request ||
                pending ||
                addr !== address ||
                wr !== write_request ||
                be !== mask ||
                wdata !== payload
            )
                $fatal(
                    1,
                    "Request mismatch address=%h/%h write=%b/%b be=%b/%b data=%h/%h",
                    addr,
                    address,
                    wr,
                    write_request,
                    be,
                    mask,
                    wdata,
                    payload
                );

            tick(0);

        end

        ready = 1;
        tick(0);

        // Keep ready asserted while the request is pending.

        repeat (3) begin

            if (!pending || request)
                $fatal(1, "Duplicate or missing transaction");

            tick(0);

        end

        ready = 0;

    endtask

    task automatic respond(
        input logic [15:0] response,
        input logic response_fault,
        input logic retirement
    );

        data = response;
        valid = 1;
        fault = response_fault;

        tick(retirement);

        valid = 0;
        fault = 0;

        #1;

        if (pending)
            $fatal(1, "Response not consumed");

    endtask

    task automatic acquire(
        input logic [47:0] bytes,
        input int number
    );

        for (
            int i = 0;
            i < number;
            i++
        ) begin

            begin_transaction(
                32'hFFFF0000 + expected_ip + i,
                0,
                2'b01,
                16'd0
            );

            respond(
                {8'd0, bytes[i*8 +: 8]},
                0,
                0
            );

            if (
                i + 1 < number &&
                (
                    !request ||
                    wr ||
                    be !== 2'b01 ||
                    dut.integer_complete
                )
            )
                $fatal(1, "Premature integer decode");

        end

    endtask

    task automatic retire_register(
        input logic [31:0] length
    );

        expected_ip = expected_ip + length;

        tick(1);

        if (
            bad ||
            ff ||
            df ||
            sf ||
            de ||
            pending
        )
            $fatal(1, "Unexpected register execution fault");

    endtask

    task automatic verify_divide_delivery;

        repeat (4) begin

            if (!de)
                $fatal(
                    1,
                    "Divide delivery disappeared"
                );

            if (commit)
                $fatal(
                    1,
                    "Faulting DIV retired"
                );

            if (pending)
                $fatal(
                    1,
                    "Unaccepted IVT request became pending"
                );

            if (dut.selected_vector !== 8'd0)
                $fatal(
                    1,
                    "Incorrect divide-error vector"
                );

            if (dut.event_kind !== 3'd1)
                $fatal(
                    1,
                    "Incorrect divide-error classification"
                );

            if (dut.origin_ip !== expected_ip[15:0] || dut.saved_ip !== expected_ip[15:0])
                $fatal(
                    1,
                    "Divide error saved incorrect IP"
                );

            if (dut.delivery_failure)
                $fatal(
                    1,
                    "Unexpected divide delivery failure"
                );

            if (request) begin

                if (
                    addr !== 32'h00000000 ||
                    wr ||
                    be !== 2'b11
                )
                    $fatal(
                        1,
                        "Malformed vector-zero IVT read"
                    );

            end

            tick(0);
            if (!request || ready || pending || wr || addr !== 32'd0 || be !== 2'b11)
                $fatal(1, "Vector-zero read changed under backpressure");

        end

        if (
            !request ||
            addr !== 32'h00000000 ||
            wr ||
            be !== 2'b11
        )
            $fatal(
                1,
                "Missing vector-zero IVT request"
            );

    endtask

    task automatic verify_stopped;

        repeat (4) begin

            if (request || pending || commit)
                $fatal(1, "Faulted CPU continued execution");

            tick(0);

        end

    endtask

    initial begin

        checks = 0;

        // -------------------------------------------------
        // ADC BX,CX
        // 0010 + 0001 + CF = 0012
        // -------------------------------------------------

        restart();

        acquire(48'h00000000CB11, 2);

        expected[3][15:0] = 16'h0012;
        expected_flags = 16'h0006;

        retire_register(2);

        if (commits != 1)
            $fatal(1, "ADC commit count");

        // -------------------------------------------------
        // ADD BX,CX using register-destination encoding.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000D903, 2);

        expected[3][15:0] = 16'h0011;
        expected_flags = 16'h0006;

        retire_register(2);

        // -------------------------------------------------
        // SUB BX,-1 using sign-extended imm8.
        // -------------------------------------------------

        restart();

        acquire(48'h000000FFEB83, 3);

        expected[3][15:0] = 16'h0011;
        expected_flags = 16'h0017;

        retire_register(3);

        // -------------------------------------------------
        // INC SP preserves CF and upper RSP.
        // -------------------------------------------------

        restart();

        acquire(48'h000000000044, 1);

        expected[4][15:0] = 16'h0401;
        expected_flags = 16'h0003;

        retire_register(1);

        // -------------------------------------------------
        // CMP AX,AX must preserve both operands.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000C039, 2);

        expected_flags = 16'h0046;

        retire_register(2);

        // -------------------------------------------------
        // MUL AX exercises explicit/implicit aliasing.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000E0F7, 2);

        expected[0][15:0] = 16'h0024;
        expected[2][15:0] = 16'h0000;

        expected_flags = 16'h0002;

        retire_register(2);

        // -------------------------------------------------
        // DIV AX reads original AX before writing AX/DX.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000F0F7, 2);

        expected[0][15:0] = 16'h0001;
        expected[2][15:0] = 16'h0000;

        retire_register(2);

        // -------------------------------------------------
        // DIV DX with DX = 0.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000F2F7, 2);

        tick(0);

        if (
            !de ||
            df ||
            sf ||
            ff ||
            bad ||
            halt ||
            commits != 0
        )
            $fatal(1, "Divide by zero");

        verify_divide_delivery();

        // -------------------------------------------------
        // Unsigned quotient overflow.
        // MOV DX,1 followed by DIV CX.
        // -------------------------------------------------

        restart();

        acquire(48'h0000000001BA, 3);

        expected[2][15:0] = 16'h0001;

        retire_register(3);

        acquire(48'h00000000F1F7, 2);

        tick(0);

        if (!de || commits != 1)
            $fatal(1, "Unsigned quotient overflow");

        verify_divide_delivery();

        // -------------------------------------------------
        // Six-byte RMW.
        // ADD word [BX+SI+1234h],1
        // DS base 10000h + 10h + 20h + 1234h
        // -------------------------------------------------

        restart();

        acquire(48'h000112348081, 6);

        begin_transaction(
            32'h00011264,
            0,
            2'b11,
            16'd0
        );

        respond(16'h7FFF, 0, 0);

        if (
            !dut.rmw_pending ||
            dut.rmw_result !== 16'h8000 ||
            dut.rmw_flags !== 16'h0896 ||
            commits != 0
        )
            $fatal(1, "RMW preparation");

        begin_transaction(
            32'h00011264,
            1,
            2'b11,
            16'h8000
        );

        expected_ip = 32'hFFF6;
        expected_flags = 16'h0896;

        respond(16'd0, 0, 1);

        if (
            dut.rmw_pending ||
            commits != 1
        )
            $fatal(1, "RMW retirement");

        // An unowned repeated response cannot retire again.

        respond(16'hDEAD, 0, 0);

        if (
            commits != 1 ||
            !request ||
            addr !== 32'hFFFFFFF6 ||
            wr ||
            be !== 2'b01
        )
            $fatal(1, "Duplicate RMW completion");

        // -------------------------------------------------
        // Register destination with BP-relative memory.
        // ADD AX,[BP-2]
        // -------------------------------------------------

        restart();

        acquire(48'h000000FE4603, 3);

        begin_transaction(
            32'h000300FE,
            0,
            2'b11,
            16'd0
        );

        expected[0][15:0] = 16'd0;
        expected_flags = 16'h0057;
        expected_ip = 32'hFFF3;

        respond(16'hFFFA, 0, 1);

        if (
            dut.rmw_pending ||
            !request ||
            wr ||
            be !== 2'b01
        )
            $fatal(1, "Memory-source ADD writeback");

        // -------------------------------------------------
        // CMP word [BX],-1 is read-only.
        // -------------------------------------------------

        restart();

        acquire(48'h000000FF3F83, 3);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        expected_flags = 16'h0046;
        expected_ip = 32'hFFF3;

        respond(16'hFFFF, 0, 1);

        if (dut.rmw_pending || wr || be !== 1)
            $fatal(1, "CMP attempted memory write");

        // -------------------------------------------------
        // TEST [BX],AX is read-only.
        // -------------------------------------------------

        restart();

        acquire(48'h000000000785, 2);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        expected_flags = 16'h0046;
        expected_ip = 32'hFFF2;

        respond(16'h8000, 0, 1);

        if (dut.rmw_pending || wr || be !== 1)
            $fatal(1, "TEST attempted memory write");

        // -------------------------------------------------
        // SHL word [BX],CL with CL = 1.
        // -------------------------------------------------

        restart();

        acquire(48'h0000000027D3, 2);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        respond(16'h8001, 0, 0);

        begin_transaction(
            32'h00010010,
            1,
            2'b11,
            16'h0002
        );

        expected_flags = 16'h0803;
        expected_ip = 32'hFFF2;

        respond(0, 0, 1);

        // -------------------------------------------------
        // DIV word [BX].
        // -------------------------------------------------

        restart();

        acquire(48'h0000000037F7, 2);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        expected[0][15:0] = 16'd3;
        expected[2][15:0] = 16'd0;

        expected_ip = 32'hFFF2;

        respond(16'd2, 0, 1);

        if (wr || dut.rmw_pending)
            $fatal(1, "DIV memory writeback");

        // -------------------------------------------------
        // Memory-sourced divide error.
        // -------------------------------------------------

        restart();

        acquire(48'h0000000037F7, 2);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        respond(16'd0, 0, 0);

        if (!de || df || commits != 0)
            $fatal(1, "Memory divide error");

        verify_divide_delivery();

        // -------------------------------------------------
        // A data fault must take priority over interpreting
        // an invalid memory response as a zero divisor.
        // -------------------------------------------------

        restart();

        acquire(48'h0000000037F7, 2);

        begin_transaction(
            32'h00010010,
            0,
            2'b11,
            16'd0
        );

        respond(16'd0, 1, 0);

        if (!df || de || commits != 0)
            $fatal(1, "Data fault priority");

        verify_stopped();

        // -------------------------------------------------
        // RMW write rejection must discard pending FLAGS.
        // -------------------------------------------------

        restart();

        acquire(48'h000112348081, 6);

        begin_transaction(
            32'h00011264,
            0,
            2'b11,
            16'd0
        );

        respond(16'h7FFF, 0, 0);

        begin_transaction(
            32'h00011264,
            1,
            2'b11,
            16'h8000
        );

        respond(0, 1, 0);

        if (
            !df ||
            de ||
            commits != 0 ||
            dut.rmw_pending
        )
            $fatal(1, "Rejected RMW write");

        verify_stopped();

        // -------------------------------------------------
        // Cancellation during outstanding RMW read.
        // -------------------------------------------------

        restart();

        acquire(48'h000112348081, 6);

        begin_transaction(
            32'h00011264,
            0,
            2'b11,
            16'd0
        );

        restart();

        // -------------------------------------------------
        // Cancellation between RMW read and write.
        // -------------------------------------------------

        acquire(48'h000112348081, 6);

        begin_transaction(
            32'h00011264,
            0,
            2'b11,
            16'd0
        );

        respond(16'h7FFF, 0, 0);

        if (!dut.rmw_pending)
            $fatal(1, "Missing prepared RMW");

        restart();

        // -------------------------------------------------
        // Cancellation during outstanding RMW write.
        // -------------------------------------------------

        acquire(48'h000112348081, 6);

        begin_transaction(
            32'h00011264,
            0,
            2'b11,
            16'd0
        );

        respond(16'h7FFF, 0, 0);

        begin_transaction(
            32'h00011264,
            1,
            2'b11,
            16'h8000
        );

        restart();

        // -------------------------------------------------
        // Segment-limit rejection.
        // ADD word [FFFFh],1
        // -------------------------------------------------

        acquire(48'h0001FFFF0681, 6);

        if (request)
            $fatal(1, "Invalid segment access reached bus");

        tick(0);

        if (!sf || df || de || commits != 0)
            $fatal(1, "Segment-limit rejection");

        verify_stopped();

        // -------------------------------------------------
        // Invalid F7 /1 extension.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000C8F7, 2);

        tick(0);

        if (
            !bad ||
            bad_byte !== 8'hF7 ||
            commits != 0
        )
            $fatal(1, "Invalid extension handling");

        verify_stopped();

        // -------------------------------------------------
        // HLT after successful integer retirement.
        // -------------------------------------------------

        restart();

        acquire(48'h00000000CB11, 2);

        expected[3][15:0] = 16'h0012;
        expected_flags = 16'h0006;

        retire_register(2);

        acquire(48'h0000000000F4, 1);

        expected_ip = 32'hFFF3;

        tick(1);

        if (!halt || commits != 2)
            $fatal(1, "HLT after integer operation");

        repeat (4) begin

            if (request || pending)
                $fatal(1, "Halted CPU issued a request");

            tick(0);

        end

        restart();

        $display(
            "R3-014 INTEGER BUS PASS checks=%0d",
            checks
        );

        $finish;

    end

    initial begin

        #1000000;

        $fatal(1, "R3-014 integer bus timeout");

    end

endmodule