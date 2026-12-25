package system_pkg;
    // Access rights use the descriptor access byte and high flags nibble.
    typedef struct packed {
        logic [15:0] selector;
        logic [31:0] base_addr, limit;
        logic [11:0] rights;
    } cache_t;
    typedef struct packed {
        logic [31:0] ip, data;
        logic [15:0] flags;
        logic wr, wide, stop, segment;
        logic [2:0] dst, index;
        cache_t cache;
    } update_t;

    function automatic cache_t decode(input logic [63:0] raw, input logic [15:0] sel);
        logic [19:0] lim;
        lim = {raw[51:48],raw[15:0]};
        return {sel,{raw[63:56],raw[39:16]},
                raw[55] ? {lim,12'hfff} : {12'd0,lim},
                raw[55:52],raw[47:40]};
    endfunction

    function automatic logic allowed(input logic [11:0] rights, input logic [31:0] lim,
        input logic [31:0] off, input logic [3:0] bytes, input logic writing);
        logic [32:0] last;
        last = {1'b0,off} + {29'd0,bytes} - 33'd1;
        return rights[7] && rights[4] &&
            (writing ? (!rights[3] && rights[1]) : (!rights[3] || rights[1])) &&
            ((!rights[3] && rights[2]) ?
                (off > lim && last <= (rights[10] ? 33'hffffffff : 33'hffff)) :
                last <= {1'b0,lim});
    endfunction
endpackage

// The ordinary bus owns the first opcode (and unprefixed 0F escape).
// This sequencer retires only at APPLY. Each beat waits for its own reply.
module x86_system (
    input logic clk, reset, start, escape_pair,
    input logic [15:0] initial_bytes, flags, cs, ss, ds, idtr_limit,
    input logic [31:0] ip, cs_base, ss_base, ds_base, idtr_base,
    input logic [7:0][63:0] regs,
    input logic ready, valid, fault,
    input logic [15:0] rdata,
    output wire active, pending, request, write_req,
    output wire [31:0] address,
    output wire [15:0] wdata,
    output wire [1:0] be,
    output wire apply, load_idtr,
    output system_pkg::update_t update,
    output logic [31:0] cr0, cr2, cr3, cr4, gdtr_base,
    output logic [15:0] gdtr_limit,
    output logic [31:0] cs_max, ss_max, ds_max,
    output logic [11:0] cs_attr, ss_attr, ds_attr,
    output system_pkg::cache_t es, fs, gs, ldtr, tr,
    output logic [7:0] vector, reason,
    output logic [15:0] error_code,
    output wire failed,
    output wire [31:0] table_base,
    output wire [15:0] table_limit,
    input logic real_cs_reload, fault_taken
);
    import system_pkg::*;
    parameter logic [15:0] CS_LIMIT=16'hffff, DS_LIMIT=16'hffff, SS_LIMIT=16'hffff;
    typedef enum logic [4:0] {IDLE, PARSE, FETCH, EXECUTE, TRANSFER, OPERAND,
        LOOKUP, CHECK_DESC, ACCESSED, TARGET, PUSH_IP, RETURN_CS, RETURN_IP,
        APPLY, FAILED} phase_t;
    phase_t phase, continuation;
    logic [31:0] commit_ip;
    logic [31:0] commit_data;
    logic [15:0] commit_flags;
    logic commit_wr;
    logic commit_wide;
    logic commit_stop;
    logic commit_segment;
    logic [2:0] commit_dst;
    logic [2:0] commit_index;
    logic [$bits(cache_t)-1:0] commit_cache;
    assign update = {commit_ip,commit_data,commit_flags,commit_wr,commit_wide,
                     commit_stop,commit_segment,commit_dst,commit_index,commit_cache};
    logic waiting, writing, op_override, addr_override;
    logic [31:0] addr;
    logic [63:0] payload, buffer_data;
    logic [2:0] beat, words;
    logic [3:0] count, used;
    logic [15:0] selector;
    logic [31:0] target_ip;
    logic [2:0] segment;
    logic [31:0] next_cr;
    logic [2:0] cr_index;
    logic wr_cr, wr_gdt, wr_idt;

    wire pe = cr0[0];
    // Ring 0 only. Real-mode CS low bits are never a CPL source.
    wire [1:0] cpl = 2'd0;
    wire op32 = cs_attr[10] ^ op_override;
    wire addr32 = cs_attr[10] ^ addr_override;
    wire [7:0] op = buffer_data[7:0];
    wire ext = op == 8'h0f;
    wire [7:0] subop = buffer_data[15:8];
    wire [7:0] modrm = ext ? buffer_data[23:16] : buffer_data[15:8];
    wire [2:0] fn = modrm[5:3], rm = modrm[2:0];
    wire regform = modrm[7:6] == 3;
    wire absolute = modrm[7:6] == 0 && rm == 6;
    wire [15:0] disp = ext ? buffer_data[39:24] : buffer_data[31:16];
    wire [15:0] offset;
    wire stack;
    x86_agu16 agu(.rm_index(rm), .direct_offset(absolute),
        .bx(regs[3][15:0]),.bp(regs[5][15:0]),.si(regs[6][15:0]),.di(regs[7][15:0]),
        .displacement(modrm[7:6]==1 ? {{8{disp[7]}},disp[7:0]} :
            (absolute || modrm[7:6]==2) ? disp : 16'd0),
        .effective_offset(offset),.uses_ss(stack));

    wire group = ext && subop == 1;
    wire movcr = ext && (subop==8'h20 || subop==8'h22);
    wire sreg = op==8'h8c || op==8'h8e;
    wire call_far = op==8'h9a;
    wire ret_far = op==8'hcb || op==8'hca;
    wire jump_far = op==8'hea || call_far;
    wire movimm = op[7:3]==5'b10111;
    wire moffs = op==8'ha1 || op==8'ha3;
    wire immalu = op==8'h0d || op==8'h05 || op==8'h2d;
    wire [3:0] width_bytes = op32 ? 4'd4 : 4'd2;
    wire [3:0] displen = addr32 ? 4'd0 : (absolute || modrm[7:6]==2) ? 4'd2 :
        modrm[7:6]==1 ? 4'd1 : 4'd0;
    // A register form never acquires displacement bytes.
    wire [3:0] required_bytes = ext && used<2 ? 4'd2 :
        movcr ? 4'd3 : group ? 4'd3+displen :
        sreg ? 4'd2+displen : jump_far ? 4'd3+width_bytes :
        op==8'hca ? 4'd3 : (movimm || immalu) ? 4'd1+width_bytes :
        moffs ? (addr32 ? 4'd5 : 4'd3) : 4'd1;
    wire [32:0] next_addr = {1'b0,ip}+{29'd0,count};
    wire [31:0] after_ip = (cs_attr[10] || (pe && ip[31:16]!=0)) ? next_addr[31:0] : {16'd0,next_addr[15:0]};
    wire [31:0] imm = op32 ? buffer_data[39:8] : {16'd0,buffer_data[23:8]};
    wire [31:0] mem_off = moffs ? (addr32 ? buffer_data[39:8] :
        {16'd0,buffer_data[23:8]}) : {16'd0,offset};
    wire use_ss = !moffs && stack;
    wire [31:0] linear = (use_ss ? ss_base : ds_base) + mem_off;
    wire store = op==8'h8c || op==8'ha3 || (group && (fn<2 || fn==4));
    wire [3:0] size = group && fn<4 ? 4'd6 : moffs ? width_bytes : 4'd2;
    wire operand_ok = allowed(use_ss ? ss_attr : ds_attr, use_ss ? ss_max : ds_max,
                              mem_off, size, store);
    wire [15:0] value = regform ? regs[rm][15:0] : payload[15:0];
    wire [15:0] visible = fn==0 ? es.selector : fn==1 ? cs : fn==2 ? ss :
                          fn==3 ? ds : fn==4 ? fs.selector : gs.selector;
    wire [31:0] cr_value = fn==0 ? cr0 : fn==2 ? cr2 : fn==3 ? cr3 : cr4;
    wire [31:0] source = regs[rm][31:0];
    wire [31:0] sp = ss_attr[10] ? regs[4][31:0] : {16'd0,regs[4][15:0]};
    wire [31:0] stride = {28'd0,width_bytes};
    wire [31:0] stack_mask = ss_attr[10] ? 32'hffffffff : 32'hffff;
    wire [31:0] push_off = (sp - 2*stride) & stack_mask;
    // TI remains in selector error codes. RPL does not.
    wire [15:0] sel_error = selector & 16'hfffc;
    wire [31:0] desc_addr = gdtr_base + {16'd0,selector[15:3],3'b0};
    wire [1:0] rpl = selector[1:0], dpl = payload[46:45];
    wire [1:0] effective_priv = rpl > cpl ? rpl : cpl;
    wire code = payload[43], conforming = code && payload[42];
    // No gates or privilege transitions. Long code is outside this model.
    wire invalid_type = !payload[44] || payload[53] ||
        (segment==1 ? (!code || (conforming ? dpl>cpl : (dpl!=cpl || rpl>cpl))) :
         segment==2 ? (code || !payload[41] || dpl!=cpl || rpl!=cpl) :
         ((code && !payload[41]) || (!conforming && effective_priv>dpl)));
    wire [15:0] final_sel = segment==1 && pe ? {selector[15:2],cpl} : selector;
    wire cache_t decoded = decode(payload,final_sel);
    wire [31:0] lhs = op32 ? regs[0][31:0] : {16'd0,regs[0][15:0]};
    wire sub = op==8'h2d;
    wire [32:0] result = op==8'h0d ? {1'b0,lhs|imm} :
        sub ? {1'b0,lhs}-{1'b0,imm} : {1'b0,lhs}+{1'b0,imm};
    wire [4:0] signbit = op32 ? 5'd31 : 5'd15;
    wire [31:0] answer = op32 ? result[31:0] : {16'd0,result[15:0]};

    // Reject stack wrap across the two far-call slots before writing either.
    wire call_ok = allowed(ss_attr,ss_max,push_off,width_bytes<<1,1) &&
                   (ss_attr[10] || push_off+2*stride<=32'h10000);
    assign active = phase!=IDLE;
    assign failed = phase==FAILED;
    assign apply = phase==APPLY && !reset;
    assign load_idtr = apply && wr_idt;
    assign table_base = op32 ? payload[47:16] : {8'd0,payload[39:16]};
    assign table_limit = payload[15:0];
    assign pending = waiting;
    assign request = !reset && !waiting && (phase==FETCH || phase==TRANSFER);
    assign address = phase==FETCH ? cs_base+next_addr[31:0] : addr+{28'd0,beat,1'b0};
    assign write_req = phase==TRANSFER && writing;
    assign be = phase==FETCH ? 2'b01 : 2'b11;
    assign wdata = write_req ? payload[{beat[1:0],4'b0} +: 16] : 16'd0;

`define R3_REJECT(V,ERR,WHY) begin \
        vector <= V; \
        error_code <= ERR; \
        reason <= WHY; \
        phase <= FAILED; \
    end

`define R3_TRANSFER(A,N,WR,DATA,DEST) begin \
        addr <= A; \
        words <= N; \
        beat <= 0; \
        writing <= WR; \
        payload <= DATA; \
        continuation <= DEST; \
        phase <= TRANSFER; \
    end

`define R3_PUT(INDEX,DATA,WIDE) begin \
        commit_dst <= INDEX; \
        commit_data <= DATA; \
        commit_wide <= WIDE; \
        commit_wr <= 1; \
    end

    always_ff @(posedge clk) begin
        if (reset) begin
            phase <= IDLE;
            waiting <= 0;
            cr0 <= 32'h60000010;
            cr2 <= 0;
            cr3 <= 0;
            cr4 <= 0;
            gdtr_base <= 0;
            gdtr_limit <= 16'hffff;
            cs_max <= {16'd0,CS_LIMIT};
            ss_max <= {16'd0,SS_LIMIT};
            ds_max <= {16'd0,DS_LIMIT};
            cs_attr <= 12'h09b;
            ds_attr <= 12'h093;
            ss_attr <= 12'h093;
            es <= {16'd0,32'd0,32'hffff,12'h093};
            fs <= {16'd0,32'd0,32'hffff,12'h093};
            gs <= {16'd0,32'd0,32'hffff,12'h093};
            ldtr <= '0;
            tr <= '0;
            vector <= 0;
            reason <= 0;
            error_code <= 0;
            {commit_ip,commit_data,commit_flags,commit_wr,commit_wide,commit_stop,commit_segment,commit_dst,commit_index,commit_cache} <= '0;
            wr_cr <= 0;
            wr_idt <= 0;
            wr_gdt <= 0;
        end else if (fault_taken) begin
            phase <= IDLE;
            vector <= 0;
            error_code <= 0;
            reason <= 0;
        end else begin
            if (real_cs_reload) begin
                cs_max <= {16'd0,CS_LIMIT};
                cs_attr <= 12'h09b;
            end
            if (request && ready) waiting <= 1;
            if (waiting && valid) waiting <= 0;
            case (phase)
                IDLE: if (start) begin
                    buffer_data <= {48'd0,initial_bytes};
                    used <= escape_pair ? 2 : 1;
                    count <= escape_pair ? 2 : 1;
                    op_override <= 0;
                    addr_override <= 0;
                    {commit_ip,commit_data,commit_flags,commit_wr,commit_wide,commit_stop,commit_segment,commit_dst,commit_index,commit_cache} <= '0;
                    commit_flags <= flags;
                    wr_cr <= 0;
                    wr_gdt <= 0;
                    wr_idt <= 0;
                    phase <= PARSE;
                end
                PARSE: begin
                    if (used!=0 && (op==8'h66 || op==8'h67)) begin
                        if (op==8'h66) op_override <= 1;
                        else addr_override <= 1;
                        used <= 0;
                        buffer_data <= 0;
                    end else if (used==0 || used<required_bytes) begin
                        if (count==15 || next_addr>{1'b0,cs_max}) `R3_REJECT(13,0,1)
                        else phase <= FETCH;
                    end else begin
                        commit_ip <= after_ip;
                        phase <= EXECUTE;
                    end
                end
                FETCH: if (waiting && valid) begin
                    if (fault) `R3_REJECT(255,0,2)
                    else begin
                        buffer_data[{used[2:0],3'b0} +: 8] <= rdata[7:0];
                        used <= used+1'b1;
                        count <= count+1'b1;
                        phase <= PARSE;
                    end
                end
                TRANSFER: if (waiting && valid) begin
                    if (fault) `R3_REJECT(255,0,3)
                    else begin
                        if (!writing) payload[{beat[1:0],4'b0} +: 16] <= rdata;
                        if (beat+1'b1==words) phase <= continuation;
                        else beat <= beat+1'b1;
                    end
                end
                EXECUTE: begin
                    phase <= APPLY;
                    if (movcr) begin
                        // Intel ignores Mod for MOV CR. No displacement follows.
                        if (!(fn==0 || fn==2 || fn==3 || fn==4)) `R3_REJECT(6,0,4)
                        else if (pe && cpl!=0) `R3_REJECT(13,0,5)
                        else if (subop==8'h20) `R3_PUT(rm,cr_value,1)
                        else if ((fn==0 && (source & 32'hfffffff0)!=32'h60000010) ||
                                 (fn==4 && source!=0) ||
                                 (fn==3 && (source & 32'hfe7)!=0))
                            `R3_REJECT(13,0,6)
                        else begin
                            wr_cr <= 1;
                            next_cr <= source;
                            cr_index <= fn;
                        end
                    end else if (sreg || group || moffs) begin
                        if ((sreg && (fn>=6 || (op==8'h8e && fn==1))) ||
                            (group && (fn==5 || fn==7 || (fn<4 && regform)))) `R3_REJECT(6,0,7)
                        else if (group && pe && cpl!=0 && (fn==2 || fn==3 || fn==6))
                            `R3_REJECT(13,0,5)
                        else if (!moffs && regform) begin
                            if (store) `R3_PUT(rm, group ? cr0 : {16'd0,visible},op32)
                            else phase <= OPERAND;
                        end else if (!moffs && addr32) `R3_REJECT(255,0,8)
                        else if (!operand_ok) `R3_REJECT(use_ss ? 12 : 13,0,9)
                        else if (!store) `R3_TRANSFER(linear,size[3:1],0,0,OPERAND)
                        else if (moffs) `R3_TRANSFER(linear,size[3:1],1,regs[0],APPLY)
                        else if (group && fn<2)
                            `R3_TRANSFER(linear,3,1,{16'd0,fn==0 ? gdtr_base : idtr_base,
                                     fn==0 ? gdtr_limit : idtr_limit},APPLY)
                        else `R3_TRANSFER(linear,1,1,{48'd0,group ? cr0[15:0] : visible},APPLY)
                    end else if (jump_far) begin
                        segment <= 1;
                        selector <= op32 ? buffer_data[55:40] : buffer_data[39:24];
                        target_ip <= imm;
                        phase <= LOOKUP;
                    end else if (ret_far) begin
                        if (!allowed(ss_attr,ss_max,sp,width_bytes<<1,0)) `R3_REJECT(12,0,10)
                        else `R3_TRANSFER(ss_base+sp,width_bytes[3:1],0,0,RETURN_IP)
                    end else if (movimm) `R3_PUT(op[2:0],imm,op32)
                    else if (immalu) begin
                        `R3_PUT(0,answer,op32)
                        commit_flags[0] <= op32 ? result[32] : result[16];
                        commit_flags[2] <= ~^answer[7:0];
                        if (op!=8'h0d) commit_flags[4] <= lhs[4]^imm[4]^answer[4];
                        commit_flags[6] <= answer==0;
                        commit_flags[7] <= answer[signbit];
                        commit_flags[11] <= op!=8'h0d &&
                            (lhs[signbit]^answer[signbit]) && (lhs[signbit]^imm[signbit]^!sub);
                    end else if (op==8'hf4) commit_stop <= 1;
                    else if (ext && subop==8'h0b) `R3_REJECT(6,0,11)
                    else `R3_REJECT(255,0,12)
                end
                OPERAND: begin
                    phase <= APPLY;
                    if (moffs) `R3_PUT(0,payload[31:0],op32)
                    else if (sreg) begin
                        segment <= fn;
                        selector <= value;
                        phase <= LOOKUP;
                    end else if (fn==2) wr_gdt <= 1;
                    else if (fn==3) wr_idt <= 1;
                    else begin
                        wr_cr <= 1;
                        cr_index <= 0;
                        next_cr <= {cr0[31:4],value[3:1],value[0]|pe};
                    end
                end
                RETURN_IP: begin
                    target_ip <= op32 ? payload[31:0] : {16'd0,payload[15:0]};
                    `R3_TRANSFER(ss_base+sp+stride,width_bytes[3:1],0,0,RETURN_CS)
                end
                RETURN_CS: begin
                    segment <= 1;
                    selector <= payload[15:0];
                    `R3_PUT(4,sp+2*stride+(op==8'hca ? {16'd0,buffer_data[23:8]} : 0),ss_attr[10])
                    phase <= LOOKUP;
                end
                LOOKUP: begin
                    commit_segment <= 1;
                    commit_index <= segment;
                    if (!pe) begin
                        commit_cache <= {selector,12'd0,selector,4'd0,32'hffff,
                                        segment==1 ? 12'h09b : 12'h093};
                        if (segment==1 && target_ip>32'hffff) `R3_REJECT(13,0,13)
                        else phase <= TARGET;
                    end else if (sel_error==0) begin
                        if (segment==1 || segment==2) `R3_REJECT(13,0,14)
                        else begin
                            commit_cache <= {selector,76'd0};
                            phase <= APPLY;
                        end
                    end else if (selector[2] || {selector[15:3],3'b111}>gdtr_limit)
                        `R3_REJECT(13,sel_error,15)
                    else `R3_TRANSFER(desc_addr,4,0,0,CHECK_DESC)
                end
                CHECK_DESC: begin
                    if (invalid_type || (ret_far && rpl!=cpl)) `R3_REJECT(13,sel_error,16)
                    else if (!payload[47]) `R3_REJECT(segment==2 ? 12 : 11,sel_error,17)
                    else if (segment==1 && target_ip>decoded.limit) `R3_REJECT(13,0,18)
                    else if (call_far && !call_ok)
                        `R3_REJECT(12,0,10)
                    else begin
                        commit_cache <= decoded | 92'd1;

                        if (payload[40]) phase <= TARGET;
                        else phase <= ACCESSED;
                    end
                end
                // Rewrite the containing word from the validated descriptor.
                // The single-master bus prevents concurrent descriptor writes.
                ACCESSED: `R3_TRANSFER(desc_addr+4,1,1,{48'd0,payload[47:32]|16'h0100},TARGET)
                TARGET: begin
                    if (segment==1) commit_ip <= target_ip;
                    if (call_far) begin
                        if (!call_ok) `R3_REJECT(12,0,10)
                        else begin
                            `R3_PUT(4,push_off,ss_attr[10])
                            `R3_TRANSFER(ss_base+push_off+stride,width_bytes[3:1],1,{48'd0,cs},PUSH_IP)
                        end
                    end else phase <= APPLY;
                end
                PUSH_IP: `R3_TRANSFER(ss_base+push_off,width_bytes[3:1],1,{32'd0,after_ip},APPLY)
                APPLY: begin
                    if (wr_cr) case (cr_index)
                        0: cr0 <= next_cr;
                        2: cr2 <= next_cr;
                        3: cr3 <= next_cr;
                        4: cr4 <= next_cr;
                        default: ;
                    endcase
                    if (wr_gdt) begin
                        gdtr_base <= table_base;
                        gdtr_limit <= table_limit;
                    end
                    if (commit_segment) case (commit_index)
                        0: es <= commit_cache;
                        1: begin cs_max <= update.cache.limit; cs_attr <= update.cache.rights; end
                        2: begin ss_max <= update.cache.limit; ss_attr <= update.cache.rights; end
                        3: begin ds_max <= update.cache.limit; ds_attr <= update.cache.rights; end
                        4: fs <= commit_cache;
                        5: gs <= commit_cache;
                        default: ;
                    endcase
                    phase <= IDLE;
                end
                default: phase <= FAILED;
            endcase
        end
    end
`undef R3_REJECT
`undef R3_TRANSFER
`undef R3_PUT
endmodule
