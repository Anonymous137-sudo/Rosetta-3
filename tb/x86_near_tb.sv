`timescale 1ns/1ps
module x86_near_tb;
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

    task automatic call_step(input logic [15:0] displacement,offset,return_ip,dest);
        acquire({displacement,8'hE8},3);
        start_tx(32'h30000+{16'd0,offset},1,3,return_ip);
        expected[4][15:0]=offset; want_ip={16'd0,dest};
        finish_tx(0,1); stores++;
    endtask

    task automatic ret_step(input logic [15:0] offset,dest,final_sp,input logic adjust);
        if (adjust) acquire(24'hFFFFC2,3);
        else acquire(24'h0000C3,1);
        start_tx(32'h30000+{16'd0,offset},0,3,0);
        expected[4][15:0]=final_sp; want_ip={16'd0,dest};
        finish_tx(dest,1); loads++;
    endtask

    initial begin
        insn=0; restart();
        call_step(1,16'h110F,16'hFFF3,16'hFFF4);
        call_step(1,16'h110D,16'hFFF7,16'hFFF8);
        ret_step(16'h110D,16'hFFF7,16'h110F,0);
        ret_step(16'h110F,16'hFFF3,16'h1111,0);
        if (commits!=4 || stores!=2 || loads!=2) $fatal(1,"Nested counts");
        acquire(24'h0000F4,1); want_ip=32'hFFF4; edge_check(1);
        repeat(3) begin
            if (!halt || request || pending) $fatal(1,"Halt");
            finish_tx(16'hE8,0);
        end
        restart();
        ret_step(16'h1111,16'hFFFA,16'h1112,1);
        acquire(24'h00F4EB,2); want_ip=32'hFFF0; edge_check(1);
        if (commits!=2 || !request || addr!==32'hFFFFFFF0) $fatal(1,"Backward JMP");
        restart(); acquire(24'h0001E8,3); start_tx(32'h3110F,1,3,16'hFFF3);
        restart(); acquire(24'h0000C3,1); start_tx(32'h31111,0,3,0);
        restart(); acquire(24'h0001E8,3); start_tx(32'h3110F,1,3,16'hFFF3);
        fault=1; finish_tx(0,0); fault=0;
        repeat (3) begin
            if (!df || sf || request || pending) $fatal(1,"Fault not sticky");
            edge_check(0);
        end
        restart(); acquire(24'h0000E9,1);
        start_tx(32'hFFFFFFF1,0,1,0); restart();
        $display("R3-013 NEAR PASS");
        $finish;
    end
endmodule
