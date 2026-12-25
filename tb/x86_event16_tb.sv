`timescale 1ns/1ps

module x86_event16_tb;

    localparam logic [7:0][63:0] SEED = {
        64'hA777_7777_0000_0000,
        64'hA666_6666_0000_0000,
        64'hA555_5555_0000_0000,
        64'hA444_4444_0000_0000,
        64'hA333_3333_0000_0000,
        64'hA222_2222_0000_0000,
        64'hA111_1111_0000_0000,
        64'hA000_0000_0000_0000
    };

    logic clk = 0;
    logic reset = 1;

    logic irq_request = 0;
    logic [7:0] irq_vector = 0;
    logic nmi_request = 0;

    wire irq_ack;
    wire nmi_ack;

    wire nmi_blocked;
    wire nmi_pending;
    wire interrupt_shadow;

    wire [31:0] idtr_base;
    wire [15:0] idtr_limit;

    wire [2:0] event_kind;
    wire [7:0] selected_vector;

    wire [15:0] origin_ip;
    wire [15:0] saved_ip;

    wire [3:0] delivery_state;
    wire entry_complete;
    wire iret_complete;

    wire delivery_failure;
    wire [3:0] failure_reason;

    wire request;
    wire [31:0] address;
    wire write_request;
    wire [15:0] wdata;
    wire [1:0] be;

    logic ready = 0;
    logic response_valid = 0;
    logic response_fault = 0;
    logic [15:0] rdata = 0;

    wire [7:0][63:0] gpr;

    wire [15:0] flags;
    wire [31:0] ip;

    wire [15:0] cs;
    wire [31:0] cs_base;

    wire [15:0] ds;
    wire [31:0] ds_base;
    wire [15:0] ds_limit;

    wire [15:0] ss;
    wire [31:0] ss_base;
    wire [15:0] ss_limit;

    wire [31:0] fetch;

    wire commit;
    wire halted;
    wire unsupported;
    wire [7:0] unsupported_byte;

    wire fetch_fault;
    wire data_fault;
    wire segment_fault;
    wire divide_error;
    wire pending;

    logic [7:0] ram [0:1048575];
    logic [7:0] rom [0:15];

    logic [7:0] service [0:1];
    logic [7:0] divide_handler [0:5];
    logic [7:0] counter [0:1];
    logic [7:0] outer_handler [0:4];
    logic [7:0] inner_handler [0:1];

    logic busy = 0;

    logic [31:0] saved_address;
    logic saved_write;
    logic [15:0] saved_data;
    logic [1:0] saved_be;

    int latency;
    int remaining;

    int cycles;
    int commits;
    int entries;
    int returns;
    int acknowledgements;

    int accepted;
    int completed;
    int writes;

    int cases_passed = 0;

    x86_bus16 #(
        .GPR_RESET_BANK(SEED)
    ) dut (
        .clk(clk),
        .reset(reset),

        .irq_request(irq_request),
        .irq_vector(irq_vector),
        .nmi_request(nmi_request),

        .irq_ack(irq_ack),
        .nmi_ack(nmi_ack),

        .nmi_blocked(nmi_blocked),
        .nmi_pending(nmi_pending),
        .interrupt_shadow(interrupt_shadow),

        .idtr_base(idtr_base),
        .idtr_limit(idtr_limit),

        .event_kind(event_kind),
        .selected_vector(selected_vector),

        .origin_ip(origin_ip),
        .saved_ip(saved_ip),

        .delivery_state(delivery_state),

        .entry_complete(entry_complete),
        .iret_complete(iret_complete),

        .delivery_failure(delivery_failure),
        .failure_reason(failure_reason),

        .mem_req_valid(request),
        .mem_req_ready(ready),

        .mem_req_address(address),
        .mem_req_write(write_request),
        .mem_req_wdata(wdata),
        .mem_req_be(be),

        .mem_rsp_valid(response_valid),
        .mem_rsp_fault(response_fault),
        .mem_rsp_rdata(rdata),

        .rax(gpr[0]),
        .rcx(gpr[1]),
        .rdx(gpr[2]),
        .rbx(gpr[3]),
        .rsp(gpr[4]),
        .rbp(gpr[5]),
        .rsi(gpr[6]),
        .rdi(gpr[7]),

        .flags(flags),
        .eip(ip),

        .cs_selector(cs),
        .cs_base(cs_base),

        .ds_selector(ds),
        .ds_base(ds_base),
        .ds_limit(ds_limit),

        .ss_selector(ss),
        .ss_base(ss_base),
        .ss_limit(ss_limit),

        .fetch_physical_address(fetch),

        .commit_pulse(commit),
        .halted(halted),

        .unsupported_instruction(unsupported),
        .unsupported_byte(unsupported_byte),

        .fetch_fault(fetch_fault),
        .data_fault(data_fault),
        .segment_fault(segment_fault),
        .divide_error(divide_error),

        .transaction_pending(pending)
    );

    function automatic logic [7:0] read_byte(
        input logic [31:0] physical
    );

        if (physical >= 32'hFFFFFFF0)
            return rom[physical[3:0]];

        if (physical < 32'h00100000)
            return ram[physical[19:0]];

        return 8'd0;

    endfunction

    function automatic logic [15:0] read_word(
        input logic [19:0] physical
    );

        return {
            ram[physical + 20'd1],
            ram[physical]
        };

    endfunction

    task automatic install_vector(
        input logic [7:0] vector,
        input logic [15:0] handler_cs,
        input logic [15:0] handler_ip
    );

        int index;

        index = int'(vector) * 4;

        ram[index] = handler_ip[7:0];
        ram[index + 1] = handler_ip[15:8];

        ram[index + 2] = handler_cs[7:0];
        ram[index + 3] = handler_cs[15:8];

    endtask

    task automatic install_handlers;

        install_vector(8'h21, 16'h1000, 16'h0100);
        install_vector(8'h00, 16'h1000, 16'h0200);
        install_vector(8'h20, 16'h1000, 16'h0300);
        install_vector(8'h02, 16'h1000, 16'h0300);
        install_vector(8'h30, 16'h1000, 16'h0400);
        install_vector(8'h31, 16'h1000, 16'h0500);

        for (int i = 0; i < 2; i++) begin

            ram[32'h10100 + i] = service[i];

            ram[32'h10300 + i] = counter[i];

            ram[32'h10500 + i] = inner_handler[i];

        end

        for (int i = 0; i < 6; i++)
            ram[32'h10200 + i] = divide_handler[i];

        for (int i = 0; i < 5; i++)
            ram[32'h10400 + i] = outer_handler[i];

    endtask

    task automatic tick;

        logic take_request;
        logic finish_request;

        #1;

        ready = !busy;

        response_valid =
            busy && remaining == 1;

        response_fault = 1'b0;
        rdata = 16'd0;

        if (response_valid) begin

            if (
                saved_address >= 32'h00100000 &&
                saved_address < 32'hFFFFFFF0
            )
                response_fault = 1'b1;

            if (
                saved_write &&
                saved_address >= 32'hFFFFFFF0
            )
                response_fault = 1'b1;

            if (
                saved_be == 2'b11 &&
                (
                    saved_address == 32'h000FFFFF ||
                    saved_address == 32'hFFFFFFFF
                )
            )
                response_fault = 1'b1;

            if (!saved_write && !response_fault) begin

                rdata[7:0] =
                    read_byte(saved_address);

                if (saved_be[1])
                    rdata[15:8] =
                        read_byte(saved_address + 32'd1);

            end

        end

        #1;

        take_request =
            request && ready && !reset;

        finish_request =
            response_valid && !reset;

        if (!reset && busy && request)
            $fatal(
                1,
                "Duplicate request during outstanding transaction"
            );

        if (take_request) begin

            if (
                be !== 2'b01 &&
                be !== 2'b11
            )
                $fatal(1, "Invalid byte enables");

            saved_address = address;
            saved_write = write_request;
            saved_data = wdata;
            saved_be = be;

        end

        clk = 1;

        #1;

        if (reset) begin

            busy = 0;
            remaining = 0;

        end else begin

            if (finish_request) begin
                if (saved_be == 2'b11)
                    $display("EV WORD %h %h %h", saved_write, saved_address,
                             saved_write ? saved_data : rdata);

                if (saved_write && !response_fault) begin

                    if (saved_be[0])
                        ram[saved_address[19:0]] =
                            saved_data[7:0];

                    if (saved_be[1])
                        ram[
                            saved_address[19:0] + 20'd1
                        ] = saved_data[15:8];

                    writes++;

                end

                busy = 0;
                remaining = 0;

                completed++;

            end else if (take_request) begin

                busy = 1;
                remaining = latency;

                accepted++;

            end else if (busy) begin

                remaining--;

            end

        end

        response_valid = 0;
        response_fault = 0;

        #1;

        clk = 0;

        #1;

        cycles++;

        if (cycles > 4000)
            $fatal(
                1,
                "Timeout IP=%h state=%d",
                ip,
                delivery_state
            );

        if (pending !== busy)
            $fatal(
                1,
                "Outstanding transaction disagreement"
            );

        if (reset)
            return;

        if (
            unsupported ||
            fetch_fault ||
            data_fault ||
            segment_fault ||
            delivery_failure
        )
            $fatal(
                1,
                "Unexpected terminal state IP=%h opcode=%h reason=%d",
                ip,
                unsupported_byte,
                failure_reason
            );

        if (fetch !== cs_base + ip)
            $fatal(
                1,
                "Physical fetch address mismatch"
            );

        for (int i = 0; i < 8; i++) begin

            if (
                gpr[i][63:16] !==
                SEED[i][63:16]
            )
                $fatal(
                    1,
                    "Upper register corruption GPR=%d",
                    i
                );

        end

        if (commit)
            commits++;

        if (nmi_ack || (irq_ack && (!irq_request || commits != 4 || ip != 32'hFFF6)))
            $fatal(1, "Unexpected interrupt acknowledgement");

        if (irq_ack || nmi_ack)
            acknowledgements++;

        if (irq_ack && nmi_ack)
            $fatal(
                1,
                "Simultaneous IRQ and NMI acknowledgement"
            );

        if (entry_complete) begin
            $display("EV ENTER %h %h %h %h %h %h %h %h %h",
                     event_kind, selected_vector, origin_ip, saved_ip,
                     cs, ip, gpr[4][15:0], flags, cs_base);

            entries++;

            if (flags[9] || flags[8])
                $fatal(
                    1,
                    "IF or TF retained during entry"
                );

            if (halted)
                $fatal(
                    1,
                    "Processor remained halted after entry"
                );

            if (
                cs_base !==
                {12'd0, cs, 4'd0}
            )
                $fatal(
                    1,
                    "Incorrect handler CS base"
                );

            if (
                read_word(
                    {4'd0, gpr[4][15:0]}
                ) !== saved_ip
            )
                $fatal(
                    1,
                    "Incorrect return IP on stack"
                );

            if (
                (
                    event_kind == 3'd1 ||
                    event_kind == 3'd4 ||
                    event_kind == 3'd5
                ) &&
                commit
            )
                $fatal(
                    1,
                    "Fault or external entry retired"
                );

            if (
                (
                    event_kind == 3'd2 ||
                    event_kind == 3'd3
                ) &&
                !commit
            )
                $fatal(
                    1,
                    "Software interrupt failed to retire"
                );

        end

        if (iret_complete) begin
            $display("EV RETURN %h %h %h %h %h", cs, ip, gpr[4][15:0], flags, cs_base);

            returns++;

            if (!commit)
                $fatal(
                    1,
                    "IRET failed to retire"
                );

            if (
                cs_base !==
                {12'd0, cs, 4'd0}
            )
                $fatal(
                    1,
                    "Incorrect IRET CS base"
                );

        end

    endtask

    task automatic restart(
        input string image
    );

        reset = 1;
        irq_request = 0;
        nmi_request = 0;
        irq_vector = 0;

        cycles = 0;
        commits = 0;
        entries = 0;
        returns = 0;
        writes = 0;
        accepted = 0;
        completed = 0;
        acknowledgements = 0;

        $display("EV BEGIN %s %0d", image, latency);
        $readmemh(image, rom);

        // Normal real-mode return to F000:FFF0.
        for (int i = 0; i < 16; i++)
            ram[32'h000FFFF0 + i] = rom[i];

        for (int i = 0; i < 32; i++)
            ram[32'h00007FE0 + i] = 8'hA5;

        install_handlers();

        tick();

        if (
            ip !== 32'h0000FFF0 ||
            cs !== 16'hF000 ||
            cs_base !== 32'hFFFF0000 ||
            fetch !== 32'hFFFFFFF0 ||
            flags !== 16'h0002 ||
            idtr_base !== 32'd0 ||
            idtr_limit !== 16'h03FF ||
            pending ||
            entry_complete ||
            iret_complete ||
            delivery_failure ||
            interrupt_shadow ||
            nmi_blocked
        )
            $fatal(
                1,
                "Architectural reset mismatch"
            );

        reset = 0;

    endtask

    task automatic finish_case(
        input int expected_commits,
        input int expected_entries,
        input int expected_returns,
        input int expected_writes
    );

        if (
            commits != expected_commits ||
            entries != expected_entries ||
            returns != expected_returns ||
            writes != expected_writes ||
            accepted != completed ||
            busy ||
            pending ||
            !halted
        )
            $fatal(
                1,
                "Accounting mismatch commits=%d entries=%d returns=%d writes=%d",
                commits,
                entries,
                returns,
                writes
            );

        if (gpr[4][15:0] !== 16'h8000)
            $fatal(
                1,
                "Unrestored stack pointer"
            );

        if (
            cs !== 16'hF000 ||
            cs_base !== 32'h000F0000
        )
            $fatal(
                1,
                "Incorrect post-IRET CS state"
            );

        repeat (4) begin

            tick();

            if (
                request ||
                commit ||
                !halted ||
                pending || irq_ack || delivery_state != 0
            )
                $fatal(
                    1,
                    "Unintended post-HLT activity"
                );

        end

        $display("EV END %0d %0d %0d", commits, writes, completed);
        cases_passed++;

    endtask

    task automatic software_case;

        restart("software.hex");

        while (!halted) begin

            tick();

            if (entry_complete) begin

                if (
                    selected_vector !== 8'h21 ||
                    event_kind !== 3'd3 ||
                    saved_ip !== 16'hFFF8 ||
                    origin_ip !== 16'hFFF6 ||
                    ip !== 32'h00000100 ||
                    cs !== 16'h1000 ||
                    gpr[4][15:0] !== 16'h7FFA
                )
                    $fatal(
                        1,
                        "Software interrupt entry mismatch"
                    );

                if (
                    read_word(20'h07FFA) !== 16'hFFF8 ||
                    read_word(20'h07FFC) !== 16'hF000 ||
                    read_word(20'h07FFE) !== 16'h0002
                )
                    $fatal(
                        1,
                        "Software interrupt frame mismatch"
                    );

            end

        end

        if (
            gpr[0][15:0] !== 16'h1235 ||
            gpr[3][15:0] !== 16'hBEEF ||
            ip !== 32'h0000FFFC ||
            flags !== 16'h0002
        )
            $fatal(
                1,
                "Software interrupt result mismatch"
            );

        finish_case(7, 1, 1, 3);

        $display(
            "SOFTWARE INTERRUPT PASS latency=%0d",
            latency
        );

    endtask

    task automatic divide_case;

        restart("divide.hex");

        while (!halted) begin

            tick();

            if (entry_complete) begin

                if (
                    selected_vector !== 8'd0 ||
                    event_kind !== 3'd1 ||
                    saved_ip !== 16'hFFF9 ||
                    origin_ip !== 16'hFFF9 ||
                    commit ||
                    ip !== 32'h00000200 ||
                    cs !== 16'h1000
                )
                    $fatal(
                        1,
                        "Divide fault entry mismatch"
                    );

            end

            if (iret_complete) begin

                if (
                    ip !== 32'h0000FFF9 ||
                    gpr[1][15:0] !== 16'd3
                )
                    $fatal(
                        1,
                        "Divide retry target mismatch"
                    );

            end

        end

        if (
            gpr[0][15:0] !== 16'd4 ||
            gpr[1][15:0] !== 16'd3 ||
            gpr[2][15:0] !== 16'd0 ||
            ip !== 32'h0000FFFC
        )
            $fatal(
                1,
                "Recovered division mismatch"
            );

        finish_case(8, 1, 1, 3);

        $display(
            "DIVIDE RECOVERY PASS latency=%0d",
            latency
        );

    endtask

    task automatic nested_case;

        restart("nested.hex");

        while (!halted) begin

            tick();

            if (entry_complete) begin

                if (entries == 1) begin

                    if (
                        selected_vector !== 8'h30 ||
                        saved_ip !== 16'hFFF5 ||
                        gpr[4][15:0] !== 16'h7FFA
                    )
                        $fatal(
                            1,
                            "Outer interrupt frame mismatch"
                        );

                end else if (entries == 2) begin

                    if (
                        selected_vector !== 8'h31 ||
                        saved_ip !== 16'h0403 ||
                        gpr[4][15:0] !== 16'h7FF4 ||
                        read_word(20'h07FF6) !== 16'h1000
                    )
                        $fatal(
                            1,
                            "Inner interrupt frame mismatch"
                        );

                end else begin

                    $fatal(
                        1,
                        "Unexpected nested entry"
                    );

                end

            end

            if (iret_complete && returns == 1) begin

                if (
                    ip !== 32'h00000403 ||
                    cs !== 16'h1000 ||
                    gpr[4][15:0] !== 16'h7FFA
                )
                    $fatal(
                        1,
                        "Nested IRET mismatch"
                    );

            end

        end

        if (
            gpr[0][15:0] !== 16'd1 ||
            gpr[1][15:0] !== 16'd1 ||
            gpr[3][15:0] !== 16'd1 ||
            gpr[2][15:0] !== 16'hABCD ||
            ip !== 32'h0000FFF9
        )
            $fatal(
                1,
                "Nested handler result mismatch"
            );

        finish_case(10, 2, 2, 6);

        $display(
            "NESTED INTERRUPT PASS latency=%0d",
            latency
        );

    endtask

    task automatic wakeup_case;

        restart("wakeup.hex");

        // Hold an IRQ pending while IF is initially clear.

        irq_request = 1;
        irq_vector = 8'h20;

        while (!halted) begin

            tick();

            if (irq_ack)
                $fatal(
                    1,
                    "IRQ accepted before STI/HLT boundary"
                );

            if (commit && ip == 32'h0000FFF5) begin

                if (!flags[9] || !interrupt_shadow)
                    $fatal(
                        1,
                        "Missing STI inhibition"
                    );

            end

        end

        if (
            ip !== 32'h0000FFF6 ||
            interrupt_shadow ||
            !flags[9]
        )
            $fatal(
                1,
                "Initial HLT state mismatch"
            );

        while (entries == 0)
            tick();

        if (
            acknowledgements != 1 ||
            selected_vector !== 8'h20 ||
            event_kind !== 3'd5 ||
            saved_ip !== 16'hFFF6 ||
            halted ||
            commit
        )
            $fatal(
                1,
                "IRQ wake-up mismatch"
            );

        // Deliberately retain the request to test
        // duplicate-delivery prevention.

        while (!halted)
            tick();

        if (
            acknowledgements != 1 ||
            gpr[1][15:0] !== 16'd1 ||
            gpr[3][15:0] !== 16'hCAFE ||
            ip !== 32'h0000FFFA ||
            !flags[9]
        )
            $fatal(
                1,
                "IRQ handler return mismatch"
            );

        finish_case(8, 1, 1, 3);

        irq_request = 0;

        $display(
            "IRQ WAKEUP PASS latency=%0d",
            latency
        );

    endtask

    event_limit_probe limits();

    initial begin
        limits.run();
        $readmemh("service.hex", service);
        $readmemh("divide_handler.hex", divide_handler);
        $readmemh("counter.hex", counter);
        $readmemh("outer.hex", outer_handler);
        $readmemh("inner.hex", inner_handler);

        for (int configuration = 0;
             configuration < 3;
             configuration++) begin

            case (configuration)

                0: latency = 1;
                1: latency = 2;
                default: latency = 5;

            endcase

            software_case();
            divide_case();
            nested_case();
            wakeup_case();

        end

        if (cases_passed != 12)
            $fatal(
                1,
                "Incomplete interrupt campaign"
            );

        $display(
            "R3-015 EVENT BUS PASS cases=%0d",
            cases_passed
        );

        $finish;

    end

endmodule

// Exercise descriptor limits independently of the reset vector. Restricting
// CS on the integrated core would prevent the initial ROM fetch itself.
module event_limit_probe;
    logic clk = 0, reset = 1, start = 0, returning = 0, valid = 0;
    logic [7:0] vector_id;
    logic [15:0] data_in, stack_limit, sp;
    wire req, wr, pending, failed, apply_entry, apply_return, retire;
    wire [31:0] addr;
    wire [15:0] data_out, flags_out;
    wire [3:0] reason;

    x86_event16 #(.IDTR_RESET_BASE(32'h100), .IDTR_RESET_LIMIT(16'h008a)) unit (
        .clk(clk), .reset(reset), .boundary(1'b0), .ordinary_commit(1'b0),
        .stopped(1'b0), .irq_request(1'b0), .irq_vector(8'd0), .nmi_request(1'b0),
        .fault_request(1'b0), .fault_vector(8'd0), .software_request(start),
        .software_trap(1'b0), .software_vector(vector_id), .software_return_ip(16'h112),
        .iret_request(returning), .sti_commit(1'b0), .current_ip(16'h110),
        .current_cs(16'h1234), .current_flags(16'h0303), .current_sp(sp),
        .ss_base(32'h20000), .ss_limit(stack_limit), .cs_limit(16'h07ff),
        .request_valid(req), .request_ready(1'b1), .request_address(addr),
        .request_write(wr), .request_wdata(data_out), .request_be(),
        .response_valid(valid), .response_fault(1'b0), .response_rdata(data_in),
        .busy(), .transaction_pending(pending), .accept_event(),
        .irq_ack(), .nmi_ack(), .nmi_blocked(), .nmi_pending(), .interrupt_shadow(),
        .entry_apply(apply_entry), .iret_apply(apply_return), .target_ip(), .target_cs(),
        .target_flags(flags_out), .target_sp(), .retire_event_instruction(retire),
        .idtr_base(), .idtr_limit(), .event_kind(), .selected_vector(),
        .origin_ip(), .saved_ip(), .delivery_state(), .entry_complete(),
        .iret_complete(), .delivery_failure(failed), .failure_reason(reason)
    );

    task automatic step();
        #1; clk = 1; #1; clk = 0; #1;
    endtask

    task automatic initiate(input bit pop, input logic [7:0] vec,
                            input logic [15:0] limit, input logic [15:0] pointer);
        reset = 1;
        vector_id = vec;
        stack_limit = limit;
        sp = pointer;
        step();
        reset = 0;
        returning = pop;
        start = !pop;
        step();
        returning = 0;
        start = 0;
        if (req) $fatal(1, "Unqualified access");
        step();
    endtask

    task automatic transfer(input logic [31:0] expected, input bit store,
                            input logic [15:0] value);
        if (!req || addr != expected || wr != store || (store && data_out != value))
            $fatal(1, "Unexpected event transaction at %h", addr);
        step();
        if (!pending || req) $fatal(1, "Duplicate or missing request");
        valid = 1;
        data_in = value;
        step();
        valid = 0;
    endtask

    task automatic reject(input logic [3:0] code);
        repeat (3) begin
            if (!failed || reason != code || req || pending || apply_entry || apply_return || retire)
                $fatal(1, "Incorrect terminal delivery failure %h", reason);
            step();
        end
    endtask

    task automatic run();
        // Vector 22h starts at 88h. Its fourth byte exceeds the inclusive limit.
        initiate(0, 8'h22, '1, 16'h8000);
        reject(1);
        initiate(0, 8'h21, 16'h7ffe, 16'h8000);
        reject(2);
        initiate(1, 0, 16'h8004, 16'h8000);
        reject(2);
        initiate(0, 8'h21, '1, 16'h0001);
        reject(2);
        initiate(0, 8'h21, '1, 16'h8000);
        transfer('h184, 0, 16'h0800);
        transfer('h186, 0, 16'h1000);
        reject(6);
        initiate(1, 0, '1, 16'h8000);
        transfer('h28000, 0, 16'h0800);
        transfer('h28002, 0, 16'h1000);
        transfer('h28004, 0, '1);
        reject(6);
        initiate(0, 8'h21, 16'h7fff, 16'h8000);
        transfer('h184, 0, 16'h07ff);
        transfer('h186, 0, 16'h1000);
        transfer('h27ffe, 1, 16'h0303);
        transfer('h27ffc, 1, 16'h1234);
        transfer('h27ffa, 1, 16'h0112);
        if (!apply_entry || !retire || flags_out != 3) $fatal(1, "Entry mask");
        initiate(1, 0, '1, 16'h8000);
        transfer('h28000, 0, 16'h07ff);
        transfer('h28002, 0, 16'h1000);
        transfer('h28004, 0, '1);
        if (!apply_return || !retire || flags_out != 16'h7fd7) $fatal(1, "IRET mask");
        $display("EVENT LIMITS PASS");
    endtask
endmodule
