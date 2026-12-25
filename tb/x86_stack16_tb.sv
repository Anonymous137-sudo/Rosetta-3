`timescale 1ns/1ps
module x86_stack16_tb;
    localparam logic [7:0][63:0] SEED = {
        64'hD177_7777_0000_0040,64'h5166_6666_0000_0020,
        64'hB055_5555_0000_0100,64'h5044_4444_0000_1111,
        64'hB033_3333_0000_FFF0,64'hD022_2222_0000_5678,
        64'hC011_1111_0000_1357,64'hA000_0000_0000_A55A};
    logic clk=0, reset=1, ready=0, valid=0, fault=0;
    logic [15:0] data;
    wire request, wr, commit, pending, halt, bad, ff, df, sf;
    wire [31:0] addr, ip, fetch, dsb, ssb, csb;
    wire [15:0] wdata, flags, ds, ss, dsl, ssl, cs;
    wire [1:0] be;
    wire [7:0][63:0] g;
    logic [7:0][63:0] expected;
    logic [31:0] insn;
    logic [15:0] value;
    x86_bus16 #(.GPR_RESET_BANK(SEED), .FLAGS_RESET_VALUE(16'h0ED7),
        .DS_RESET_SELECTOR(16'h1000), .SS_RESET_SELECTOR(16'h3000),
        .SS_RESET_LIMIT(16'hFFFE)) dut (
        .clk(clk), .reset(reset), .mem_req_valid(request), .mem_req_ready(ready),
        .mem_req_address(addr), .mem_req_write(wr), .mem_req_be(be),
        .mem_req_wdata(wdata), .mem_rsp_valid(valid), .mem_rsp_fault(fault),
        .mem_rsp_rdata(data), .rax(g[0]), .rcx(g[1]), .rdx(g[2]), .rbx(g[3]),
        .rsp(g[4]), .rbp(g[5]), .rsi(g[6]), .rdi(g[7]), .flags(flags),
        .eip(ip), .cs_selector(cs), .cs_base(csb), .ds_selector(ds), .ds_base(dsb),
        .ds_limit(dsl), .ss_selector(ss), .ss_base(ssb), .ss_limit(ssl),
        .fetch_physical_address(fetch), .commit_pulse(commit), .halted(halt),
        .irq_request(1'b0), .irq_vector(8'd0), .nmi_request(1'b0),
        .irq_ack(), .nmi_ack(), .nmi_blocked(), .nmi_pending(),
        .interrupt_shadow(), .idtr_base(), .idtr_limit(),
        .event_kind(), .selected_vector(), .origin_ip(), .saved_ip(),
        .delivery_state(), .entry_complete(), .iret_complete(),
        .delivery_failure(), .failure_reason(),
        .unsupported_instruction(bad), .unsupported_byte(), .divide_error(), .transaction_pending(pending),
        .fetch_fault(ff), .data_fault(df), .segment_fault(sf));

    task automatic tick;
        #2; clk=1; #2; clk=0; #2;
        if ({cs,csb,ds,dsb,dsl,ss,ssb,ssl,flags} !==
            {16'hF000,32'hFFFF0000,16'h1000,32'h10000,16'hFFFF,
             16'h3000,32'h30000,16'hFFFE,16'h0ED7})
            $fatal(1,"Segment/FLAGS drift %h",insn);
        if (bad || ff || fetch !== (32'hFFFF0000 + ip))
            $fatal(1,"Unexpected stop/fetch %h",insn);
    endtask

    task automatic unchanged;
        if (commit || g !== SEED || ip !== 32'hFFF0)
            $fatal(1,"Forbidden mutation %h",insn);
    endtask

    task automatic restart;
        reset=1; ready=0; valid=1; data=16'hDEAD; fault=0;
        tick(); unchanged();
        if (pending || request || df || sf) $fatal(1,"Reset did not cancel");
        reset=0; valid=0; #1;
    endtask

    task automatic accept(input logic [31:0] a, input logic write_req,
                          input logic [1:0] mask);
        // Backpressure and response delay are independent.
        repeat (2) begin
            if (!request || pending || addr !== a || wr !== write_req || be !== mask ||
                (write_req && wdata !== value))
                $fatal(1,"Request mismatch insn=%h actual=%h expected=%h",insn,addr,a);
            tick(); unchanged();
        end
        ready=1; tick(); ready=0; unchanged();
        repeat (2) begin
            if (request || !pending) $fatal(1,"Duplicate or lost request");
            tick(); unchanged();
        end
    endtask

    task automatic reply(input logic [15:0] d, input logic f);
        data=d; valid=1; fault=f; tick(); valid=0; fault=0; #1;
        if (pending) $fatal(1,"Response not consumed");
    endtask

    task automatic acquire(input int n);
        for (int j=0;j<n;j++) begin
            accept(32'hFFFF_FFF0+j,0,1);
            reply({8'h00,insn[j*8 +: 8]},0);
            unchanged();
            if (j+1<n && (!request || be!=1 || wr)) $fatal(1,"Premature operand");
        end
    endtask

    task automatic opcode(input logic [7:0] op);
        insn={24'd0,op};
        restart();
        acquire(1);
        if (!dut.stack_op || dut.stack_index !== op[2:0] ||
            dut.stack_pop !== op[3] || dut.stack_push !== !op[3] ||
            dut.execution.move_length !== 4'd1 || !dut.use_stack ||
            dut.need_more_bytes || dut.unsupported_opcode || !dut.decoded)
            $fatal(1,"Stack decode %h",op);
    endtask

    task automatic one(input logic [7:0] op);
        logic [2:0] idx;
        idx=op[2:0];
        opcode(op);
        value=SEED[idx][15:0];
        accept(op[3] ? 32'h31111 : 32'h3110F,!op[3],2'b11);
        reply(16'hCAFE,0);
        expected=SEED;
        expected[4][15:0]=op[3] ? 16'h1113 : 16'h110F;
        if (op[3]) expected[idx][15:0]=16'hCAFE;
        if (!commit || g !== expected || ip !== 32'hFFF1 || halt || sf || df)
            $fatal(1,"Stack retirement %h",op);
        // An unowned response cannot trigger another writeback.
        reply(16'hDEAD,0);
        if (commit || g !== expected || ip !== 32'hFFF1 || !request ||
            addr !== 32'hFFFF_FFF1 || be !== 2'b01)
            $fatal(1,"Duplicate retirement %h",op);
    endtask

    initial begin
        for (int i=0;i<16;i++) one(8'h50+i[7:0]);
        for (int i=0;i<2;i++) begin
            opcode(i==0 ? 8'h54 : 8'h5C);
            value=16'h1111;
            accept(i==0 ? 32'h3110F : 32'h31111,i==0,2'b11);
            restart(); // reset coincident with response
            opcode(i==0 ? 8'h54 : 8'h5C);
            accept(i==0 ? 32'h3110F : 32'h31111,i==0,2'b11);
            reply(16'hFFFF,1);
            repeat(3) begin
                unchanged();
                if (!df || sf || request || pending) $fatal(1,"Fault not sticky");
                tick();
            end
        end
        restart(); accept(32'hFFFF_FFF0,0,1); restart();
        // FFFE is legal in a full segment but crosses this fixture's FFFE limit.
        insn=32'h00FFFEBC;
        acquire(3); tick();
        expected=SEED; expected[4][15:0]=16'hFFFE;
        if (!commit || g !== expected || ip !== 32'hFFF3) $fatal(1,"MOV SP");
        ready=1; #1;
        if (!request || addr !== 32'hFFFF_FFF3 || wr || be !== 1) $fatal(1,"Fetch");
        tick(); ready=0; reply(16'h0058,0);
        if (request || commit) $fatal(1,"POP exceeded SS limit");
        repeat (3) begin
            tick();
            if (!sf || df || commit || pending || request || g !== expected ||
                ip !== 32'hFFF3) $fatal(1,"Segment fault changed state");
        end
        restart(); insn=32'hF4; acquire(1); tick();
        if (!halt || !commit || g !== SEED || ip !== 32'hFFF1) $fatal(1,"HLT");
        repeat (3) begin
            reply(16'h0054,0);
            if (!halt || request || pending || commit || ip !== 32'hFFF1 ||
                g !== SEED) $fatal(1,"Halt inhibition");
        end
        restart();
        $display("R3-012 STACK RTL PASS encodings=16");
        $finish;
    end
endmodule
