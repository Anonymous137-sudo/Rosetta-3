module x86_bus16 #(
    parameter logic [31:0] IDTR_RESET_BASE = 32'h00000000,
    parameter logic [15:0] IDTR_RESET_LIMIT = 16'h03FF,
    parameter logic [15:0] CS_LIMIT = 16'hFFFF,
    parameter logic [63:0] GPR_RESET_VALUE = 64'd0,
    parameter logic [15:0] FLAGS_RESET_VALUE = 16'h0002,
    parameter logic [15:0] DS_RESET_SELECTOR = 16'h0000,
    parameter logic [15:0] SS_RESET_SELECTOR = 16'h0000,
    // Test fixtures may override the hidden base independently of SS.
    parameter logic [31:0] SS_RESET_BASE = {12'd0, SS_RESET_SELECTOR, 4'd0},
    parameter logic [15:0] DS_RESET_LIMIT = 16'hFFFF,
    parameter logic [15:0] SS_RESET_LIMIT = 16'hFFFF,
    parameter logic [7:0][63:0] GPR_RESET_BANK = {8{GPR_RESET_VALUE}}
) (
    input  logic        clk,
    input  logic        reset,
    input  logic        irq_request,
    input  logic [7:0]  irq_vector,
    input  logic        nmi_request,

    output wire         irq_ack,
    output wire         nmi_ack,

    output wire         nmi_blocked,
    output wire         nmi_pending,
    output wire         interrupt_shadow,

    output wire [31:0]  idtr_base,
    output wire [15:0]  idtr_limit,

    output wire [2:0]   event_kind,
    output wire [7:0]   selected_vector,

    output wire [15:0]  origin_ip,
    output wire [15:0]  saved_ip,

    output wire [3:0]   delivery_state,

    output wire         entry_complete,
    output wire         iret_complete,

    output wire         delivery_failure,
    output wire [3:0]   failure_reason,

    output wire         mem_req_valid,
    input  logic        mem_req_ready,

    output wire [31:0]  mem_req_address,
    output wire         mem_req_write,
    output wire [15:0]  mem_req_wdata,
    output wire [1:0]   mem_req_be,

    input  logic        mem_rsp_valid,
    input  logic [15:0] mem_rsp_rdata,
    input  logic        mem_rsp_fault,

    output wire [63:0]  rax,
    output wire [63:0]  rcx,
    output wire [63:0]  rdx,
    output wire [63:0]  rbx,
    output wire [63:0]  rsp,
    output wire [63:0]  rbp,
    output wire [63:0]  rsi,
    output wire [63:0]  rdi,

    output wire [15:0]  flags,
    output wire [31:0]  eip,

    output wire [15:0]  cs_selector,
    output wire [31:0]  cs_base,

    output wire [15:0]  ds_selector,
    output wire [31:0]  ds_base,
    output wire [15:0] ds_limit, ss_selector, ss_limit,
    output wire [31:0] ss_base,

    output wire [31:0]  fetch_physical_address,

    output wire         commit_pulse,
    output wire         halted,

    output logic        unsupported_instruction,
    output logic [7:0]  unsupported_byte,

    output logic        fetch_fault,
    output logic        data_fault,
    output logic        segment_fault,

    output wire         divide_error,

    output wire [31:0] cr0,
    output wire [31:0] cr2,
    output wire [31:0] cr3,
    output wire [31:0] cr4,
    output wire [31:0] gdtr_base,
    output wire [15:0] gdtr_limit,
    output wire [31:0] cs_max,
    output wire [31:0] ss_max,
    output wire [31:0] ds_max,
    output wire [11:0] cs_attr,
    output wire [11:0] ss_attr,
    output wire [11:0] ds_attr,
    output wire       diagnostic,
    output wire [7:0] exception_vector,
    output wire [15:0] exception_code,
    output wire [7:0] diagnostic_reason,
    output wire [31:0] fault_ip,
    output wire [1:0] cpl,
    output wire       protected_mode,
    output wire [15:0] es_selector,
    output wire [31:0] es_base_addr,
    output wire [31:0] es_limit,
    output wire [11:0] es_rights,
    output wire [15:0] fs_selector,
    output wire [31:0] fs_base_addr,
    output wire [31:0] fs_limit,
    output wire [11:0] fs_rights,
    output wire [15:0] gs_selector,
    output wire [31:0] gs_base_addr,
    output wire [31:0] gs_limit,
    output wire [11:0] gs_rights,
    output wire [15:0] ldtr_selector,
    output wire [31:0] ldtr_base_addr,
    output wire [31:0] ldtr_limit,
    output wire [11:0] ldtr_rights,
    output wire [15:0] tr_selector,
    output wire [31:0] tr_base_addr,
    output wire [31:0] tr_limit,
    output wire [11:0] tr_rights,
    output wire         transaction_pending
);

    import x86_integer16_pkg::*;

    wire system_pkg::cache_t es;
    assign es_selector = es.selector;
    assign es_base_addr = es.base_addr;
    assign es_limit = es.limit;
    assign es_rights = es.rights;
    wire system_pkg::cache_t fs;
    assign fs_selector = fs.selector;
    assign fs_base_addr = fs.base_addr;
    assign fs_limit = fs.limit;
    assign fs_rights = fs.rights;
    wire system_pkg::cache_t gs;
    assign gs_selector = gs.selector;
    assign gs_base_addr = gs.base_addr;
    assign gs_limit = gs.limit;
    assign gs_rights = gs.rights;
    wire system_pkg::cache_t ldtr;
    assign ldtr_selector = ldtr.selector;
    assign ldtr_base_addr = ldtr.base_addr;
    assign ldtr_limit = ldtr.limit;
    assign ldtr_rights = ldtr.rights;
    wire system_pkg::cache_t tr;
    assign tr_selector = tr.selector;
    assign tr_base_addr = tr.base_addr;
    assign tr_limit = tr.limit;
    assign tr_rights = tr.rights;

    wire system_pkg::update_t change;
    wire sys_active, sys_pending, sys_request, sys_write, sys_apply, sys_failed, sys_idt;
    wire [31:0] sys_addr, new_base;
    wire [15:0] sys_data, new_limit, sys_err;
    wire [1:0] sys_be;
    wire [7:0] sys_vector, sys_reason;
    logic pm_fault;
    logic [7:0] pm_vector, pm_reason;
    assign protected_mode = cr0[0];
    assign cpl = 0;
    wire real_ud = sys_failed && !protected_mode && sys_vector==6;
    assign diagnostic = (sys_failed && !real_ud) || pm_fault;
    assign exception_vector = sys_failed ? sys_vector : pm_vector;
    assign exception_code = sys_failed ? sys_err : 16'd0;
    assign fault_ip = diagnostic ? eip : 0;
    assign diagnostic_reason = sys_failed ? sys_reason : pm_reason;
    logic [47:0] instruction_bytes;

    wire integer_recognized;
    wire integer_complete;
    wire integer_invalid;
    wire integer_memory;
    wire integer_dest_rm;
    wire integer_immediate_present;
    wire integer_write_result;
    wire integer_write_pair;
    wire integer_memory_writeback;
    wire integer_direct;

    wire [2:0] integer_rm;
    wire [2:0] integer_reg;
    wire [3:0] integer_length;
    wire [7:0] integer_count;

    wire [15:0] integer_immediate;
    wire [15:0] integer_displacement;
    wire [15:0] integer_result;
    wire [15:0] integer_result_high;
    wire [15:0] integer_flags;

    wire integer_operation_t integer_operation;

    wire integer_divide_error;

    logic rmw_pending;
    logic [15:0] rmw_result;
    logic [15:0] rmw_flags;
    logic [3:0] byte_count;
    localparam logic [3:0] BUFFER_BYTES = 4'd6;
    wire [1:0] legacy_count = byte_count > 3 ? 2'd3 : byte_count[1:0];
    wire legacy_decoded, legacy_more, legacy_bad;
    wire mr, complete, reg_move, load, store, direct_offset, uses_ss;
    wire [2:0] rm_index, src, dst;
    wire [3:0] length;
    wire [15:0] displacement, ea;

    wire flow, flow_complete, near_call, near_ret, taken;
    wire [3:0] flow_size;
    wire [15:0] fallthrough, destination, cleanup;
    x86_flow16 control (
        .bytes(instruction_bytes[23:0]), .count(byte_count),
        .ip(eip[15:0]), .flags(flags), .recognized(flow),
        .complete(flow_complete), .is_call(near_call), .is_ret(near_ret),
        .taken(taken), .size(flow_size), .fallthrough(fallthrough),
        .target(destination), .cleanup(cleanup)
    );
    // One-byte opcodes. The bus holds both opcode and source state
    // until the response edge, so no second SP or operand latch is needed.
    wire stack_op = byte_count == 4'd1 && instruction_bytes[7:4] == 4'h5;
    wire stack_pop = stack_op && instruction_bytes[3];
    wire stack_push = stack_op && !instruction_bytes[3];
    wire [2:0] stack_index = instruction_bytes[2:0];
    wire stack_access = stack_op || near_call || near_ret;
    wire push_word = stack_push || near_call;
    wire [15:0] next_sp = rsp[15:0] + (push_word ? 16'hFFFE : 16'd2) + cleanup;
    wire [15:0] stack_offset = push_word ? next_sp : rsp[15:0];
    wire use_stack = stack_access || ((mr || integer_memory) && uses_ss);
    wire [31:0] segment_base = use_stack ? ss_base : ds_base;


    logic outstanding;

        wire event_busy;
    wire event_accept, ss_shadow;
    wire event_pending;

    wire event_request_valid;
    wire [31:0] event_request_address;
    wire event_request_write;
    wire [15:0] event_request_wdata;
    wire [1:0] event_request_be;

    wire entry_apply;
    wire iret_apply;

    wire [15:0] event_target_ip;
    wire [15:0] event_target_cs;
    wire [15:0] event_target_sp;
    wire [15:0] event_target_flags;

    wire event_retire;

    wire ordinary_request_valid;
    wire [31:0] ordinary_request_address;
    wire ordinary_request_write;
    wire [15:0] ordinary_request_wdata;
    wire [1:0] ordinary_request_be;

    logic fetch_offered;

    wire [7:0] event_opcode =
        instruction_bytes[7:0];

    wire event_byte_present =
        byte_count != 4'd0;

    wire is_int3 =
        event_byte_present &&
        event_opcode == 8'hCC;

    wire is_int_imm =
        event_byte_present &&
        event_opcode == 8'hCD;

    wire is_into =
        event_byte_present &&
        event_opcode == 8'hCE;

    wire is_iret =
        event_byte_present &&
        event_opcode == 8'hCF;

    wire is_cli =
        event_byte_present &&
        event_opcode == 8'hFA;

    wire is_sti =
        event_byte_present &&
        event_opcode == 8'hFB;

    wire is_escape =
        event_byte_present &&
        event_opcode == 8'h0F;

    wire is_ud2 =
        is_escape &&
        byte_count == 4'd2 &&
        instruction_bytes[15:8] == 8'h0B;

    wire event_opcode_recognized =
        is_int3 ||
        is_int_imm ||
        is_into ||
        is_iret ||
        is_cli ||
        is_sti ||
        is_escape;

    wire event_needs_second_byte =
        (is_int_imm || is_escape) &&
        byte_count == 4'd1;

    wire event_invalid_escape =
        is_escape &&
        byte_count == 4'd2 &&
        !is_ud2;

    wire event_instruction_complete =
        event_opcode_recognized &&
        !event_needs_second_byte &&
        !event_invalid_escape;

    wire sys_decode = (byte_count==1 &&
        (cs_attr[10] || eip[31:16]!=0 || event_opcode inside {8'h66,8'h67,8'h8c,8'h8e,8'hea,8'h9a,8'hcb,8'hca})) ||
        (byte_count==2 && is_escape && !is_ud2);
    wire terminal_diagnostic =
        diagnostic ||
        unsupported_instruction ||
        fetch_fault ||
        data_fault ||
        segment_fault ||
        delivery_failure;

    wire sys_start = sys_decode && !sys_active && !reset && !event_busy &&
        !terminal_diagnostic && !outstanding && !halted;
    wire event_instruction_ready =
        !sys_decode && !sys_active &&
        !reset &&
        !halted &&
        !terminal_diagnostic &&
        !event_busy &&
        !outstanding &&
        event_instruction_complete;

    wire software_request =
        event_instruction_ready &&
        (
            is_int3 ||
            is_int_imm ||
            (is_into && flags[11])
        );

    wire software_trap =
        is_int3 || is_into;

    wire [7:0] software_vector =
        is_int3 ? 8'd3 :
        is_into ? 8'd4 :
        instruction_bytes[15:8];

    wire [15:0] software_return_ip =
        eip[15:0] +
        (is_int_imm ? 16'd2 : 16'd1);

    wire iret_request =
        event_instruction_ready && is_iret;

    wire invalid_opcode_fault =
        event_instruction_ready && is_ud2;

    wire control_commit =
        event_instruction_ready &&
        (
            is_cli ||
            is_sti ||
            (is_into && !flags[11])
        );

    wire [15:0] control_flags =
        is_cli ? (flags & 16'hFDFF) :
        is_sti ? (flags | 16'h0200) :
        flags;

    wire architectural_boundary =
        !reset &&
        !terminal_diagnostic &&
        !event_busy &&
        !outstanding &&
        !fetch_offered &&
        !rmw_pending &&
        byte_count == 4'd0;

    wire decoded;
    wire need_more_bytes;
    wire unsupported_opcode;

    wire is_load_ax;
    wire is_store_ax;

    wire [15:0] memory_offset;
    wire [15:0] offset = stack_access ? stack_offset : ((mr || integer_memory) ? ea : memory_offset);
    wire [7:0][63:0] gpr;

    wire stopped;
    wire memory_instruction;
    wire segment_violation;

    wire request_accepted;
    wire response_accepted;

    wire execute_request;
    wire memory_complete;

    wire pm_external = protected_mode && architectural_boundary &&
        (((nmi_request || nmi_pending) && !nmi_blocked && !ss_shadow) ||
            (irq_request && flags[9] && !interrupt_shadow));
    wire bad_stack_size = ss_attr[10] && stack_access;
    assign stopped =
        sys_decode || sys_active ||
        halted ||
        terminal_diagnostic ||
        event_busy;

    x86_modrm16 modrm (
        .bytes(instruction_bytes[31:0]), .count(byte_count), .recognized(mr),
        .complete(complete), .length(length), .mode(), .reg_index(),
        .rm_index(rm_index), .source_index(src), .destination_index(dst),
        .displacement(displacement), .direct_offset(direct_offset),
        .reg_move(reg_move), .load(load), .store(store)
    );

    x86_agu16 agu (
        .rm_index(integer_recognized ? integer_rm : rm_index),
        .direct_offset(integer_recognized ? integer_direct : direct_offset),
        .bx(rbx[15:0]), .bp(rbp[15:0]), .si(rsi[15:0]), .di(rdi[15:0]),
        .displacement(
            integer_recognized ? integer_displacement : displacement
        ),
        .effective_offset(ea),
        .uses_ss(uses_ss)
    );

        assign decoded =
        event_opcode_recognized
        ? 1'b0
        : integer_recognized
        ? integer_complete
        : flow
        ? flow_complete
        : (
            stack_op ||
            (mr ? complete : legacy_decoded)
        );

    assign need_more_bytes =
        event_opcode_recognized
        ? event_needs_second_byte
        : integer_recognized
        ? (!integer_complete && !integer_invalid)
        : flow
        ? !flow_complete
        : (
            !stack_op &&
            (mr ? !complete : legacy_more)
        );

    assign unsupported_opcode =
        event_opcode_recognized
        ? event_invalid_escape
        : integer_recognized
        ? integer_invalid
        : !flow && !stack_op && !mr && legacy_bad;

    assign memory_instruction =
        event_opcode_recognized
        ? 1'b0
        : integer_recognized
        ? integer_memory
        : stack_access ||
          (
              mr
              ? (load || store)
              : (is_load_ax || is_store_ax)
          );
    // Validate each acquired byte before issuing the fetch. The IP wraps
    // between instructions, never between bytes of a single instruction.
    wire [32:0] fetch_offset = {1'b0,eip} + {29'd0,byte_count};
    wire bad_fetch = need_more_bytes && fetch_offset > {1'b0,cs_max};
    wire bad_branch = flow_complete && !near_ret && ({16'd0,destination}>cs_max);
    wire bad_return = response_accepted && near_ret && !mem_rsp_fault &&
                      ({16'd0,mem_rsp_rdata}>cs_max);
    assign segment_violation = bad_fetch || bad_branch ||
        (memory_instruction && !system_pkg::allowed(use_stack ? ss_attr : ds_attr,
            use_stack ? ss_max : ds_max,{16'd0,offset},4'd2,
            ordinary_request_write || (integer_memory && integer_memory_writeback)));

    x86_memory_decode16 acquisition_decoder (
        .instruction_bytes(instruction_bytes[23:0]),
        .byte_count(legacy_count),
        .decoded(legacy_decoded),
        .need_more_bytes(legacy_more),
        .unsupported_opcode(legacy_bad),
        .is_load_ax(is_load_ax),
        .is_store_ax(is_store_ax),
        .memory_offset(memory_offset)
    );

        assign ordinary_request_valid =
        !reset &&
        !stopped &&
        !outstanding &&
        !pm_external && !bad_stack_size && !segment_violation &&
        (
            (
                need_more_bytes &&
                byte_count < BUFFER_BYTES
            ) ||
            memory_instruction
        );

    assign ordinary_request_address =
        memory_instruction
        ? segment_base + {16'd0, offset}
        : fetch_physical_address + {28'd0, byte_count};

    assign ordinary_request_write =
        integer_recognized
        ? (integer_memory && rmw_pending)
        : push_word ||
          (
              !stack_access &&
              memory_instruction &&
              (mr ? store : is_store_ax)
          );

    assign ordinary_request_wdata =
        integer_recognized
        ? (rmw_pending ? rmw_result : 16'd0)
        : near_call
        ? fallthrough
        : stack_push
        ? gpr[stack_index][15:0]
        : ordinary_request_write
        ? (mr ? gpr[src][15:0] : rax[15:0])
        : 16'd0;

    assign ordinary_request_be =
        memory_instruction ? 2'b11 : 2'b01;

    assign mem_req_valid =
        sys_active ? sys_request :
        event_busy
        ? event_request_valid
        : ordinary_request_valid && !event_accept;

    assign mem_req_address =
        sys_active ? sys_addr :
        event_busy
        ? event_request_address
        : ordinary_request_address;

    assign mem_req_write =
        sys_active ? sys_write :
        event_busy
        ? event_request_write
        : ordinary_request_write;

    assign mem_req_wdata =
        sys_active ? sys_data :
        event_busy
        ? event_request_wdata
        : ordinary_request_wdata;

    assign mem_req_be =
        sys_active ? sys_be :
        event_busy
        ? event_request_be
        : ordinary_request_be;

    assign request_accepted =
        !sys_active &&
        !event_busy &&
        mem_req_valid &&
        mem_req_ready;

    assign response_accepted =
        !reset &&
        !event_busy &&
        outstanding &&
        mem_rsp_valid;

    assign transaction_pending =
        outstanding || event_pending || sys_pending;

    assign execute_request =
        !reset &&
        !stopped &&
        !outstanding &&
        !segment_violation &&
        decoded &&
        !memory_instruction;

    // Instruction bytes and byte_count remain stable
    // throughout an outstanding transaction.
    assign memory_complete =
        response_accepted &&
        memory_instruction &&
        !mem_rsp_fault &&
        !bad_return &&
        !stopped;

    x86_integer_decode16 integer_decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .cl(rcx[7:0]),

        .recognized(integer_recognized),
        .complete(integer_complete),
        .invalid_extension(integer_invalid),

        .operation(integer_operation),
        .instruction_length(integer_length),

        .mode(),
        .reg_index(integer_reg),
        .rm_index(integer_rm),

        .displacement(integer_displacement),
        .direct_offset(integer_direct),

        .memory_operand(integer_memory),
        .destination_is_rm(integer_dest_rm),

        .immediate_present(integer_immediate_present),
        .immediate(integer_immediate),
        .shift_count(integer_count),

        .write_result(integer_write_result),
        .write_pair(integer_write_pair),
        .memory_writeback(integer_memory_writeback)
    );

    wire [15:0] rm_value =
        integer_memory ? mem_rsp_rdata : gpr[integer_rm][15:0];

    wire [15:0] reg_value =
        gpr[integer_reg][15:0];

    wire [15:0] lhs_i =
        integer_dest_rm ? rm_value : reg_value;

    wire [15:0] rhs_i =
        integer_immediate_present ? integer_immediate :
        integer_dest_rm ? reg_value : rm_value;

    wire int_reg_exec =
        integer_complete && execute_request;

    wire int_read =
        integer_memory && memory_complete && !rmw_pending;

    wire int_write =
        integer_memory && memory_complete && rmw_pending;

    wire int_enable =
        int_reg_exec || int_read;

    // A zero effective count leaves the operand unchanged.
    wire no_change =
        (
            (integer_operation inside {
                INT_ROL, INT_ROR, INT_RCL, INT_RCR,
                INT_SHL, INT_SHR, INT_SAR
            }) &&
            integer_count[4:0] == 5'd0
        ) ||
        (
            (integer_operation inside {INT_RCL, INT_RCR}) &&
            integer_count[4:0] == 5'd17
        );

    x86_integer16 integer_unit (
        .enable(int_enable),
        .operation(integer_operation),

        .lhs(lhs_i),
        .rhs(rhs_i),

        .ax(rax[15:0]),
        .dx(rdx[15:0]),

        .flags_in(flags),
        .shift_count(integer_count),

        .result(integer_result),
        .result_high(integer_result_high),
        .flags_out(integer_flags),

        .divide_error(integer_divide_error)
    );

    wire int_fault =
        int_enable && integer_divide_error;

    wire begin_rmw =
        int_read &&
        integer_memory_writeback &&
        !no_change &&
        !int_fault;

    // Memory destinations retire only after write acknowledgement.
    wire integer_commit =
        (int_enable && !int_fault && !begin_rmw) ||
        int_write;

        wire synchronous_fault =
        int_fault || invalid_opcode_fault || real_ud;

    wire [7:0] synchronous_vector =
        int_fault ? 8'd0 : 8'd6;

    wire ordinary_commit_now =
        integer_commit ||
        (
            execute_request &&
            !integer_recognized
        ) ||
        (
            memory_complete &&
            !integer_recognized
        ) ||
        control_commit;

    assign divide_error =
        event_busy &&
        event_kind == 3'd1 &&
        selected_vector == 8'd0;

    x86_system #(.CS_LIMIT(CS_LIMIT),.SS_LIMIT(SS_RESET_LIMIT),.DS_LIMIT(DS_RESET_LIMIT))
    system_unit (
        .clk, .reset, .start(sys_start), .escape_pair(byte_count==2),
        .initial_bytes(instruction_bytes[15:0]), .flags, .cs(cs_selector),
        .ss(ss_selector), .ds(ds_selector), .idtr_limit, .ip(eip), .cs_base, .ss_base,
        .ds_base, .idtr_base, .regs(gpr), .ready(mem_req_ready), .valid(mem_rsp_valid),
        .fault(mem_rsp_fault), .rdata(mem_rsp_rdata), .active(sys_active),
        .pending(sys_pending), .request(sys_request), .write_req(sys_write),
        .address(sys_addr), .wdata(sys_data), .be(sys_be), .apply(sys_apply),
        .load_idtr(sys_idt), .update(change), .cr0, .cr2, .cr3, .cr4,
        .gdtr_base, .gdtr_limit, .cs_max, .ss_max, .ds_max, .cs_attr, .ss_attr,
        .ds_attr, .es, .fs, .gs, .ldtr, .tr, .vector(sys_vector), .reason(sys_reason),
        .error_code(sys_err), .failed(sys_failed), .table_base(new_base),
        .table_limit(new_limit), .fault_taken(real_ud && event_accept), .real_cs_reload(entry_apply || iret_apply)
    );

    x86_event16 #(
        .IDTR_RESET_BASE(IDTR_RESET_BASE),
        .IDTR_RESET_LIMIT(IDTR_RESET_LIMIT)
    ) events (
        .clk(clk),
        .reset(reset),

        .ss_shadow, .load_idtr(sys_idt), .new_base, .new_limit,
        .load_ss(sys_apply && change.segment && change.index==2),
        .boundary(architectural_boundary && !protected_mode),
        .ordinary_commit(ordinary_commit_now || sys_apply),
        .stopped(terminal_diagnostic || protected_mode),

        .irq_request(irq_request),
        .irq_vector(irq_vector),
        .nmi_request(nmi_request),

        .fault_request(synchronous_fault),
        .fault_vector(synchronous_vector),

        .software_request(software_request),
        .software_trap(software_trap),
        .software_vector(software_vector),
        .software_return_ip(software_return_ip),

        .iret_request(iret_request),

        .sti_commit(
            control_commit && is_sti
        ),

        .current_ip(eip[15:0]),
        .current_cs(cs_selector),
        .current_flags(flags),
        .current_sp(rsp[15:0]),

        .ss_base(ss_base),
        .ss_limit(ss_limit),
        .cs_limit(CS_LIMIT),

        .request_valid(event_request_valid),
        .request_ready(mem_req_ready),

        .request_address(event_request_address),
        .request_write(event_request_write),
        .request_wdata(event_request_wdata),
        .request_be(event_request_be),

        .response_valid(
            event_busy && mem_rsp_valid
        ),

        .response_fault(mem_rsp_fault),
        .response_rdata(mem_rsp_rdata),

        .busy(event_busy),
        .transaction_pending(event_pending),
        .accept_event(event_accept),

        .irq_ack(irq_ack),
        .nmi_ack(nmi_ack),

        .nmi_blocked(nmi_blocked),
        .nmi_pending(nmi_pending),
        .interrupt_shadow(interrupt_shadow),

        .entry_apply(entry_apply),
        .iret_apply(iret_apply),

        .target_ip(event_target_ip),
        .target_cs(event_target_cs),
        .target_flags(event_target_flags),
        .target_sp(event_target_sp),

        .retire_event_instruction(event_retire),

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
        .failure_reason(failure_reason)
    );    

    x86_retire16 #(
        .GPR_RESET_VALUE(GPR_RESET_VALUE),
        .FLAGS_RESET_VALUE(FLAGS_RESET_VALUE),
        .GPR_RESET_BANK(GPR_RESET_BANK),
        .SS_RESET_SELECTOR(SS_RESET_SELECTOR), .SS_RESET_BASE(SS_RESET_BASE),
        .SS_RESET_LIMIT(SS_RESET_LIMIT), .DS_RESET_LIMIT(DS_RESET_LIMIT),
        .DS_RESET_SELECTOR(DS_RESET_SELECTOR)
    ) execution (
        .clk(clk),
        .reset(reset),

        .system_apply(sys_apply), .change,
        .event_apply(
            entry_apply || iret_apply
        ),

        .event_retire(event_retire),

        .event_ip(event_target_ip),
        .event_cs(event_target_cs),
        .event_sp(event_target_sp),
        .event_flags(event_target_flags),

        .control_commit(control_commit),
        .control_flags(control_flags),
        .control_length(4'd1),

        .integer_commit(integer_commit),

        .integer_write_result(
            integer_write_result &&
            !no_change &&
            !(integer_memory && integer_dest_rm)
        ),

        .integer_write_pair(integer_write_pair),

        .integer_destination(
            integer_dest_rm ? integer_rm : integer_reg
        ),

        .integer_result(
            rmw_pending ? rmw_result : integer_result
        ),

        .integer_result_high(integer_result_high),

        .integer_flags(
            rmw_pending ? rmw_flags : integer_flags
        ),

        .integer_length(integer_length),

        .execute_request(
            execute_request && !integer_recognized
        ),
        .instruction_bytes(instruction_bytes[23:0]),
        .byte_count(legacy_count),

        .memory_complete(
            memory_complete && !integer_recognized
        ),
        .stack_op(stack_access), .next_sp(next_sp),
        .redirect(flow_complete), .redirect_ip(near_ret ? mem_rsp_rdata : destination),
        .memory_load(stack_access ? stack_pop : (mr ? load : is_load_ax)),
        .reg_move(reg_move), .move_source(src),
        .move_destination(stack_op ? stack_index : (mr ? dst : 3'd0)),
        .move_length(flow ? flow_size : (stack_op ? 4'd1 : (mr ? length : 4'd3))),
        .memory_rdata(mem_rsp_rdata),

        .rax(rax),
        .gpr(gpr),

        .eip(eip),
        .flags(flags),

        .cs_selector(cs_selector),
        .cs_base(cs_base),

        .ds_selector(ds_selector),
        .ds_base(ds_base), .ds_limit(ds_limit),
        .ss_selector(ss_selector), .ss_base(ss_base), .ss_limit(ss_limit),

        .fetch_physical_address(fetch_physical_address),
        .halted(halted),
        .commit_pulse(commit_pulse)
    );

    assign rcx = gpr[1];
    assign rdx = gpr[2];
    assign rbx = gpr[3];
    assign rsp = gpr[4];
    assign rbp = gpr[5];
    assign rsi = gpr[6];
    assign rdi = gpr[7];

         always_ff @(posedge clk) begin

        if (reset) begin

            instruction_bytes <= 48'd0;
            byte_count <= 4'd0;

            outstanding <= 1'b0;
            fetch_offered <= 1'b0;

            unsupported_instruction <= 1'b0;
            unsupported_byte <= 8'd0;

            fetch_fault <= 1'b0;
            data_fault <= 1'b0;
            segment_fault <= 1'b0;

            rmw_pending <= 1'b0;
            rmw_result <= 16'd0;
            rmw_flags <= 16'd0;

            pm_fault <= 0;
            pm_vector <= 0;
            pm_reason <= 0;
        end else if (sys_apply) begin
            instruction_bytes <= 0;
            byte_count <= 0;
            fetch_offered <= 0;
        end else if (event_accept) begin

            // A synchronous fault may consume a qualified
            // memory response on this same edge.

            instruction_bytes <= 48'd0;
            byte_count <= 4'd0;

            outstanding <= 1'b0;
            fetch_offered <= 1'b0;

            rmw_pending <= 1'b0;
            rmw_result <= 16'd0;
            rmw_flags <= 16'd0;

        end else if (entry_apply || iret_apply) begin

            instruction_bytes <= 48'd0;
            byte_count <= 4'd0;

            outstanding <= 1'b0;
            fetch_offered <= 1'b0;

            rmw_pending <= 1'b0;
            rmw_result <= 16'd0;
            rmw_flags <= 16'd0;

        end else if (!stopped) begin

            if (
                ordinary_request_valid &&
                !memory_instruction &&
                !mem_req_ready
            )
                fetch_offered <= 1'b1;

            if (request_accepted) begin

                outstanding <= 1'b1;
                fetch_offered <= 1'b0;

            end

            if (pm_external || bad_stack_size) begin
                pm_fault <= 1;
                pm_vector <= bad_stack_size ? 8'hff : ((nmi_request || nmi_pending) ? 8'd2 : irq_vector);
                pm_reason <= bad_stack_size ? 8'd8 : 8'd21;
            end else if (protected_mode && (synchronous_fault || software_request || iret_request)) begin
                pm_fault <= 1;
                pm_vector <= synchronous_fault ? synchronous_vector :
                    (iret_request ? 8'hff : software_vector);
                pm_reason <= 19;
                outstanding <= 0;
            end else if (response_accepted) begin

                outstanding <= 1'b0;

                rmw_pending <= begin_rmw;

                rmw_result <=
                    begin_rmw
                    ? integer_result
                    : 16'd0;

                rmw_flags <=
                    begin_rmw
                    ? integer_flags
                    : 16'd0;

                if (mem_rsp_fault) begin

                    if (memory_instruction)
                        data_fault <= 1'b1;
                    else
                        fetch_fault <= 1'b1;

                end else if (bad_return) begin

                    if (protected_mode) begin
                        pm_fault <= 1;
                        pm_vector <= memory_instruction && use_stack && !bad_return ? 12 : 13;
                        pm_reason <= 20;
                    end else segment_fault <= 1'b1;

                end else if (memory_instruction) begin

                    if (!begin_rmw) begin

                        instruction_bytes <= 48'd0;
                        byte_count <= 4'd0;

                    end

                end else begin

                    if (byte_count < BUFFER_BYTES) begin

                        instruction_bytes[
                            {byte_count[2:0], 3'b000} +: 8
                        ] <= mem_rsp_rdata[7:0];

                        byte_count <= byte_count + 4'd1;

                    end else begin

                        fetch_fault <= 1'b1;

                    end

                end

            end else if (
                execute_request ||
                control_commit
            ) begin

                instruction_bytes <= 48'd0;
                byte_count <= 4'd0;

            end else if (!outstanding) begin

                if (
                    unsupported_opcode ||
                    (
                        need_more_bytes &&
                        byte_count == BUFFER_BYTES
                    )
                ) begin

                    if (protected_mode) begin
                        pm_fault <= 1;
                        pm_vector <= 8'hff;
                        pm_reason <= 12;
                    end else unsupported_instruction <= 1'b1;

                    unsupported_byte <=
                        instruction_bytes[7:0];

                end else if (segment_violation) begin

                    if (protected_mode) begin
                        pm_fault <= 1;
                        pm_vector <= memory_instruction && use_stack && !bad_return ? 12 : 13;
                        pm_reason <= 20;
                    end else segment_fault <= 1'b1;

                end
            end
        end
    end
endmodule
