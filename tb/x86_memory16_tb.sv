`timescale 1ns/1ps

module x86_memory16_tb;

    localparam logic [63:0] SEED =
        64'hFEDC_BA98_7654_3210;

    localparam logic [15:0] FLAGS_SEED =
        16'h0ED7;

    logic clk = 1'b0;
    logic reset = 1'b1;

    wire req_valid;
    logic req_ready = 1'b0;

    wire [31:0] req_address;
    wire req_write;
    wire [15:0] req_wdata;
    wire [1:0] req_be;

    logic rsp_valid = 1'b0;
    logic [15:0] rsp_rdata = 16'd0;
    logic rsp_fault = 1'b0;

    wire [63:0] rax;
    wire [63:0] rcx;
    wire [63:0] rdx;
    wire [63:0] rbx;
    wire [63:0] rsp;
    wire [63:0] rbp;
    wire [63:0] rsi;
    wire [63:0] rdi;

    wire [15:0] flags;
    wire [31:0] eip;

    wire [15:0] cs_selector;
    wire [31:0] cs_base;

    wire [15:0] ds_selector;
    wire [31:0] ds_base;

    wire [31:0] fetch_address;

    wire commit;
    wire halted;
    wire unsupported;
    wire [7:0] unsupported_byte;
    wire fetch_fault;
    wire data_fault;
    wire segment_fault;
    wire pending;

    int unsigned commits = 0;

    always #5 clk = ~clk;

    x86_bus16 #(
        .GPR_RESET_VALUE(SEED),
        .FLAGS_RESET_VALUE(FLAGS_SEED),
        .DS_RESET_SELECTOR(16'h0010)
    ) dut (
        .clk(clk),
        .reset(reset),

        .mem_req_valid(req_valid),
        .mem_req_ready(req_ready),
        .mem_req_address(req_address),
        .mem_req_write(req_write),
        .mem_req_wdata(req_wdata),
        .mem_req_be(req_be),

        .mem_rsp_valid(rsp_valid),
        .mem_rsp_rdata(rsp_rdata),
        .mem_rsp_fault(rsp_fault),

        .rax(rax),
        .rcx(rcx),
        .rdx(rdx),
        .rbx(rbx),
        .rsp(rsp),
        .rbp(rbp),
        .rsi(rsi),
        .rdi(rdi),

        .flags(flags),
        .eip(eip),

        .cs_selector(cs_selector),
        .cs_base(cs_base),

        .ds_selector(ds_selector),
        .ds_base(ds_base), .ds_limit(), .ss_selector(), .ss_base(), .ss_limit(),

        .fetch_physical_address(fetch_address),

        .commit_pulse(commit),
        .halted(halted),

        .unsupported_instruction(unsupported),
        .unsupported_byte(unsupported_byte),

        .fetch_fault(fetch_fault),
        .data_fault(data_fault),
        .segment_fault(segment_fault),

        .irq_request(1'b0), .irq_vector(8'd0), .nmi_request(1'b0),
        .irq_ack(), .nmi_ack(), .nmi_blocked(), .nmi_pending(),
        .interrupt_shadow(), .idtr_base(), .idtr_limit(),
        .event_kind(), .selected_vector(), .origin_ip(), .saved_ip(),
        .delivery_state(), .entry_complete(), .iret_complete(),
        .delivery_failure(), .failure_reason(),
        .divide_error(), .transaction_pending(pending)
    );

    task automatic sample_cycle;
        @(negedge clk);

        if (commit)
            commits++;

        if (rcx !== SEED || rdx !== SEED ||
            rbx !== SEED || rsp !== SEED ||
            rbp !== SEED || rsi !== SEED ||
            rdi !== SEED)
            $fatal(1, "Non-destination GPR changed");

        if (rax[63:16] !== SEED[63:16])
            $fatal(1, "Upper RAX bits changed");

        if (flags !== FLAGS_SEED)
            $fatal(1, "Memory operation changed FLAGS");

        if (cs_selector !== 16'hF000 ||
            cs_base !== 32'hFFFF_0000)
            $fatal(1, "CS state changed");

        if (ds_selector !== 16'h0010 ||
            ds_base !== 32'h0000_0100)
            $fatal(1, "DS state mismatch");

        if (fetch_address !== cs_base + eip)
            $fatal(1, "Fetch address mismatch");
    endtask

    task automatic apply_reset;
        reset = 1'b1;
        req_ready = 1'b0;

        sample_cycle();

        if (rax !== SEED ||
            eip !== 32'h0000_FFF0 ||
            pending || commit || halted ||
            unsupported || fetch_fault ||
            data_fault || segment_fault)
            $fatal(1, "Reset recovery failed");

        reset = 1'b0;
        rsp_valid = 1'b0;
        rsp_fault = 1'b0;

        #1;
    endtask

    task automatic accept_request(
        input logic [31:0] address,
        input logic write_access,
        input logic [1:0] enables
    );
        if (!req_valid ||
            req_address !== address ||
            req_write !== write_access ||
            req_be !== enables)
            $fatal(1, "Unexpected memory request at %08h",
                   req_address);

        req_ready = 1'b1;

        sample_cycle();

        req_ready = 1'b0;

        if (!pending || req_valid || commit)
            $fatal(1, "Invalid outstanding request state");
    endtask

    task automatic respond(
        input logic [15:0] value,
        input logic fault
    );
        rsp_valid = 1'b1;
        rsp_rdata = value;
        rsp_fault = fault;

        sample_cycle();

        rsp_valid = 1'b0;
        rsp_fault = 1'b0;

        #1;
    endtask

    task automatic fetch_byte(
        input logic [31:0] address,
        input logic [7:0] value
    );
        accept_request(address, 1'b0, 2'b01);

        respond({8'h00, value}, 1'b0);

        if (commit)
            $fatal(1, "Fetch produced a commit");
    endtask

    task automatic fetch_three(
        input logic [31:0] address,
        input logic [23:0] bytes
    );
        fetch_byte(address, bytes[7:0]);

        fetch_byte(
            address + 32'd1,
            bytes[15:8]
        );

        fetch_byte(
            address + 32'd2,
            bytes[23:16]
        );
    endtask

    initial begin
        apply_reset();

        if (req_address !== 32'hFFFF_FFF0)
            $fatal(1, "Incorrect initial fetch");

        repeat (3) begin
            sample_cycle();

            if (!req_valid ||
                req_address !== 32'hFFFF_FFF0 ||
                commit || pending)
                $fatal(1, "Request failed under backpressure");
        end

        fetch_three(
            32'hFFFF_FFF0,
            24'h02_01_A1
        );

        // DS.base 0x100 + offset 0x201.
        accept_request(
            32'h0000_0301,
            1'b0,
            2'b11
        );

        repeat (4) begin
            sample_cycle();

            if (!pending || req_valid ||
                commit || rax !== SEED ||
                eip !== 32'h0000_FFF0)
                $fatal(1, "State changed during load latency");
        end

        respond(16'hBEEF, 1'b0);

        if (rax !== 64'hFEDC_BA98_7654_BEEF ||
            eip !== 32'h0000_FFF3 ||
            !commit || commits != 1)
            $fatal(1, "Load retirement failed");

        fetch_three(
            32'hFFFF_FFF3,
            24'h02_03_A3
        );

        if (req_wdata !== 16'hBEEF)
            $fatal(1, "Incorrect store data");

        accept_request(
            32'h0000_0303,
            1'b1,
            2'b11
        );

        respond(16'd0, 1'b0);

        if (!commit ||
            eip !== 32'h0000_FFF6 ||
            rax !== 64'hFEDC_BA98_7654_BEEF ||
            commits != 2)
            $fatal(1, "Store retirement failed");

        // An unsolicited response must not commit again.
        respond(16'hDEAD, 1'b0);

        if (commit || commits != 2 ||
            eip !== 32'h0000_FFF6)
            $fatal(1, "Duplicate response caused retirement");

        apply_reset();

        fetch_three(
            32'hFFFF_FFF0,
            24'h02_01_A1
        );

        accept_request(
            32'h0000_0301,
            1'b0,
            2'b11
        );

        respond(16'hFFFF, 1'b1);

        if (!data_fault || commit ||
            rax !== SEED ||
            eip !== 32'h0000_FFF0 ||
            req_valid)
            $fatal(1, "Data fault handling failed");

        apply_reset();

        accept_request(
            32'hFFFF_FFF0,
            1'b0,
            2'b01
        );

        respond(16'd0, 1'b1);

        if (!fetch_fault || data_fault ||
            commit || req_valid)
            $fatal(1, "Fetch fault handling failed");

        apply_reset();

        fetch_three(
            32'hFFFF_FFF0,
            24'hFF_FF_A1
        );

        sample_cycle();

        if (!segment_fault || commit ||
            req_valid || data_fault)
            $fatal(1, "DS limit rejection failed");

        apply_reset();

        fetch_three(
            32'hFFFF_FFF0,
            24'h02_03_A3
        );

        accept_request(
            32'h0000_0303,
            1'b1,
            2'b11
        );

        // Reset has priority over a simultaneous response.
        rsp_valid = 1'b1;
        rsp_rdata = 16'hAAAA;

        apply_reset();

        if (commits != 2)
            $fatal(1, "Reset produced an unexpected commit");

        $display(
            "R3-010 RTL PASS (memory transactions, faults and reset)"
        );

        $finish;
    end

    initial begin
        #10000;

        $fatal(1, "R3-010 RTL timeout");
    end

endmodule