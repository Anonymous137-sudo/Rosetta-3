`timescale 1ns/1ps
module x86_flow_fault_tb;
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
    logic [31:0] want_ip;
    int commits,stores,loads;

    x86_bus16 #(.CS_LIMIT(16'hFFF9), .GPR_RESET_BANK(SEED), .FLAGS_RESET_VALUE(16'h0ED7),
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

    task automatic edge_check(input logic retired);
        tick();
        if (commit!==retired || g!==expected || ip!==want_ip)
            $fatal(1,"Bad retirement ip=%h expected=%h",ip,want_ip);
        if (commit) commits++;
    endtask

    task automatic restart;
        reset=1; valid=1; ready=0; fault=0; data=16'hDEAD;
        want_ip=32'hFFF0; expected=SEED; commits=0; loads=0; stores=0;
        edge_check(0);
        if (sf || df || halt || request || pending) $fatal(1,"Reset");
        reset=0; valid=0; #1;
    endtask

    task automatic start_tx(input logic [31:0] address,input logic write_req,
                            input logic [1:0] mask,input logic [15:0] payload);
        repeat (2) begin
            #1;
            if (!request || pending || addr!==address || wr!==write_req ||
                be!==mask || wdata!==payload) $fatal(1,"Bad request at %h",addr);
            edge_check(0);
        end
        ready=1; edge_check(0);
        repeat (4) begin
            if (!pending || request) $fatal(1,"Repeated request");
            edge_check(0);
        end
        ready=0;
    endtask

    task automatic finish_tx(input logic [15:0] response,input logic retired);
        valid=1; data=response; edge_check(retired); valid=0; #1;
        if (pending) $fatal(1,"Pending response");
    endtask

    task automatic acquire(input logic [23:0] code,input int n);
        insn={8'd0,code};
        for(int i=0;i<n;i++) begin
            start_tx(32'hFFFF0000+want_ip+i,0,1,0);
            finish_tx({8'd0,code[i*8 +: 8]},0);
            if (i+1<n && (!request || be!==1 || wr || dut.flow_complete))
                $fatal(1,"Premature execution");
        end
    endtask


    task automatic stopped;
        repeat(3) begin
            if (!sf || df || halt || pending || request || commits!=0)
                $fatal(1,"CS violation escaped");
            edge_check(0);
        end
    endtask

    initial begin
        insn=0;
        restart(); acquire(24'h0007E8,3);
        if (request) $fatal(1,"Invalid CALL issued a write");
        edge_check(0); stopped();
        restart(); acquire(24'h0008EB,2);
        if (request) $fatal(1,"Invalid JMP issued fetch");
        edge_check(0); stopped();
        restart(); acquire(24'h0004C2,3);
        start_tx(32'h31111,0,3,0);
        finish_tx(16'hFFFA,0); stopped();
        restart(); acquire(24'h0000C3,1);
        start_tx(32'h31111,0,3,0);
        fault=1; finish_tx(16'hFFFF,0);
        if (!df || sf || request || pending) $fatal(1,"Memory fault priority");
        // Reset FLAGS has ZF set. JNE ignores the illegal hypothetical target.
        restart(); acquire(24'h000875,2);
        want_ip=32'hFFF2; edge_check(1);
        if (sf || !request || addr!==32'hFFFFFFF2) $fatal(1,"JNE fallthrough");
        restart(); acquire(24'h000874,2); edge_check(0); stopped();
        restart(); acquire(24'h0007EB,2);
        want_ip=32'hFFF9; edge_check(1);
        if (sf || !request || addr!==32'hFFFFFFF9) $fatal(1,"Inclusive CS limit");
        acquire(24'h0000E9,1);
        if (request) $fatal(1,"Byte beyond CS issued");
        edge_check(0);
        if (!sf || df || request || commits!=1) $fatal(1,"Truncated fetch fault");
        $display("R3-013 FLOW FAULT PASS");
        $finish;
    end
endmodule
