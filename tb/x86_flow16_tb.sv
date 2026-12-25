`timescale 1ns/1ps
module x86_flow16_tb;
    logic [23:0] bytes;
    logic [3:0] count;
    logic [15:0] ip, flags;
    wire recognized, complete, is_call, is_ret, taken;
    wire [3:0] size;
    wire [15:0] fallthrough, target, cleanup;
    x86_flow16 dut(.*);

    function automatic logic predicate(input logic [3:0] code,input logic [4:0] f);
        logic c,p,z,s,o;
        {c,p,z,s,o}=f;
        case(code)
            0:return o;         1:return !o;
            2:return c;         3:return !c;
            4:return z;         5:return !z;
            6:return c||z;      7:return !c&&!z;
            8:return s;         9:return !s;
            10:return p;       11:return !p;
            12:return s!=o;    13:return s==o;
            14:return z||s!=o; 15:return !z&&s==o;
            default:return 0;
        endcase
    endfunction

    task automatic vector_test(input logic [23:0] code,input logic [3:0] n,
                               input logic [15:0] start_ip, expected);
        ip=start_ip; bytes=code;
        for(int i=0;i<int'(n);i++) begin
            count=i[3:0]; #1;
            if (recognized !== (i!=0) || complete || is_call || is_ret || taken)
                $fatal(1,"Early decode %h count %d",code,i);
        end
        count=n; #1;
        if (!recognized || !complete || !taken || size!==n || target!==expected ||
            fallthrough!==(start_ip+{12'd0,n}) ||
            is_call!==(code[7:0]==8'hE8) ||
            is_ret!==((code[7:0]==8'hC2)||(code[7:0]==8'hC3)) ||
            cleanup!==(code[7:0]==8'hC2 ? code[23:8] : 16'd0))
            $fatal(1,"Flow %h target %h expected %h",code,target,expected);
    endtask

    initial begin
        ip=16'hFFF0; count=2;
        for(int i=0;i<16;i++) begin
            for(int j=0;j<32;j++) begin
                flags=16'h0002;
                {flags[0],flags[2],flags[6],flags[7],flags[11]}=j[4:0];
                bytes={16'h00FC,4'h7,i[3:0]}; #1;
                if (!recognized || !complete || size!==2 || is_call || is_ret ||
                    taken!==predicate(i[3:0],j[4:0]) ||
                    target!==(predicate(i[3:0],j[4:0]) ? 16'hFFEE : 16'hFFF2))
                    $fatal(1,"Jcc %d flags %h",i,flags);
                count=1; #1;
                if (!recognized || complete || taken) $fatal(1,"Truncated Jcc");
                count=2;
            end
        end
        vector_test(24'h0080EB,2,16'h0000,16'hFF82);
        vector_test(24'h007FEB,2,16'hFFFE,16'h007F);
        vector_test(24'h0000EB,2,16'hFFFE,16'h0000);
        vector_test(24'h8000E9,3,16'h0000,16'h8003);
        vector_test(24'h7FFFE9,3,16'hFFFD,16'h7FFF);
        vector_test(24'hFFFFE9,3,16'hFFFD,16'hFFFF);
        vector_test(24'h0000E8,3,16'hFFFD,16'h0000);
        vector_test(24'h8000E8,3,16'h0000,16'h8003);
        vector_test(24'h0000C3,1,16'hFFFF,16'h0000);
        vector_test(24'hFFFFC2,3,16'h0000,16'h0003);
        for(int i=0;i<256;i++) begin
            bytes={16'd0,i[7:0]}; count=1; #1;
            if (recognized!==((i>=112&&i<=127)||i==235||i==233||i==232||i==195||i==194))
                $fatal(1,"Opcode recognition %h",bytes);
        end
        $display("R3-013 FLOW PASS predicates=512");
        $finish;
    end
endmodule
