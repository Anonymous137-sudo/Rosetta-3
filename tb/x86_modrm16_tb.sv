`timescale 1ns/1ps
module x86_modrm16_tb;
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
    int fd, rc, count;
    logic [31:0] insn, pa;
    logic [3:0] len;
    logic [2:0] dest;
    logic [15:0] value;
    logic [1:0] kind; // 0 register, 1 load, 2 store, 3 segment fault
    logic stack_seg;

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
        if (bad || halt || ff || fetch !== (32'hFFFF0000 + ip))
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

    initial begin
        fd=$fopen("modrm.vec","r");
        if (fd == 32'sd0)$fatal(1,"Unable to open modrn.vec");
        count=0;
        rc=$fscanf(fd,"%h %h %h %h %h %h %h",insn,len,kind,pa,dest,value,stack_seg);
        while (rc==7) begin
            restart(); acquire(int'(len));
            expected=SEED;
            if (kind!=0 && dut.use_stack !== stack_seg) $fatal(1,"Wrong segment");
            if (kind==3) begin
                if (request) $fatal(1,"Segment overrun reached bus");
                tick(); unchanged();
                if (!sf || df || request) $fatal(1,"Missing segment fault");
            end else begin
                if (kind==0) begin
                    if (request) $fatal(1,"Register move used memory");
                    tick();
                end else begin
                    accept(pa,kind==2,3);
                    reply(16'hC39A,0);
                end
                if (kind!=2) expected[dest][15:0]=value;
                if (g !== expected || ip !== 32'hFFF0+{28'd0,len} || !commit || sf || df)
                    $fatal(1,"Bad retirement %h",insn);
                reply(16'hDEAD,0);
                if (commit || g !== expected || ip !== 32'hFFF0+{28'd0,len})
                    $fatal(1,"Duplicate commit");
            end
            count++;
            rc=$fscanf(fd,"%h %h %h %h %h %h %h",insn,len,kind,pa,dest,value,stack_seg);
        end
        $fclose(fd);
        if (count<512) $fatal(1,"Incomplete matrix");
        // Every prefix of a four-byte direct load and store. Cancel a fetch
        // with a simultaneous response, then recover on the next reset.
        for (int op=0;op<2;op++) begin
            insn = op==0 ? 32'h1234_0689 : 32'h1234_068B;
            value=16'hA55A;
            for (int n=0;n<4;n++) begin
                restart(); acquire(n);
                accept(32'hFFFF_FFF0+n,0,1); restart();
            end
            restart(); acquire(4); accept(32'h11234,op==0,3); restart();
            restart(); acquire(4); accept(32'h11234,op==0,3);
            reply(16'hFFFF,1); unchanged();
            if (!df || sf || request) $fatal(1,"Bad bus fault");
        end
        restart();
        $display("R3-011 MATRIX PASS vectors=%0d",count);
        $finish;
    end
    initial begin #2000000; $fatal(1,"Timeout"); end
endmodule
