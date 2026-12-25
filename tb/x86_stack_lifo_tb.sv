`timescale 1ns/1ps
module x86_stack_lifo_tb;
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
    logic [7:0] ram [0:3];
    logic [31:0] expected_ip;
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


    task automatic edge_check(input logic retire);
        tick();
        if (commit !== retire || ip !== expected_ip || g !== expected ||
            sf || df || halt) $fatal(1,"LIFO architectural state");
    endtask

    task automatic transfer(input logic [7:0] op, input logic [1:0] lane,
                            input logic [15:0] word_value, input logic [15:0] final_sp);
        logic [31:0] target;
        insn={24'd0,op};
        target=32'h3110D+{30'd0,lane};
        #1;
        if (!request || wr || be !== 2'b01 || addr !== 32'hFFFF0000+expected_ip)
            $fatal(1,"Missing opcode fetch");
        ready=1; edge_check(0); ready=0;
        data={8'd0,op}; valid=1; edge_check(0); valid=0; #1;
        if (!request || wr !== !op[3] || addr !== target || be !== 2'b11 ||
            (!op[3] && wdata !== word_value)) $fatal(1,"LIFO request");
        ready=1; edge_check(0);
        repeat (5) begin
            if (request || !pending) $fatal(1,"Duplicate LIFO request");
            edge_check(0);
        end
        ready=0;
        if (op[3]) begin
            data={ram[lane+2'd1],ram[lane]};
            if (data !== word_value) $fatal(1,"Little endian order");
            expected[op[2:0]][15:0]=word_value;
        end else begin
            data=0;
            ram[lane]=wdata[7:0];
            ram[lane+2'd1]=wdata[15:8];
        end
        expected[4][15:0]=final_sp;
        expected_ip=expected_ip+32'd1;
        valid=1; edge_check(1); valid=0;
        if (pending) $fatal(1,"LIFO transaction did not complete");
    endtask

    initial begin
        expected=SEED; expected_ip=32'hFFF0; data=0; insn=0;
        edge_check(0); reset=0;
        transfer(8'h50,2,16'hA55A,16'h110F);
        transfer(8'h51,0,16'h1357,16'h110D);
        if ({ram[0],ram[1],ram[2],ram[3]} !== 32'h57135AA5)
            $fatal(1,"Unexpected byte layout");
        transfer(8'h5A,0,16'h1357,16'h110F);
        transfer(8'h5F,2,16'hA55A,16'h1111);
        edge_check(0);
        $display("R3-012 LIFO RTL PASS");
        $finish;
    end
endmodule
