module x86_bus16 #(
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

    output logic        divide_error,

    output wire         transaction_pending
);

    import x86_integer16_pkg::*;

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
    // Borrow indicates a target above the inclusive limit.
    function automatic logic outside_cs(input logic [15:0] address);
        logic [16:0] remaining;
        remaining = {1'b0,CS_LIMIT} - {1'b0,address};
        return remaining[16];
    endfunction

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
    wire [15:0] segment_limit = use_stack ? ss_limit : ds_limit;

    logic outstanding;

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

    assign stopped =
        halted ||
        unsupported_instruction ||
        fetch_fault ||
        data_fault ||
        segment_fault ||
        divide_error;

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
        integer_recognized ? integer_complete :
        flow ? flow_complete : (stack_op || (mr ? complete : legacy_decoded));
    assign need_more_bytes =
        integer_recognized ? (!integer_complete && !integer_invalid) :
        flow ? !flow_complete : (!stack_op && (mr ? !complete : legacy_more));
    assign unsupported_opcode =
        integer_recognized ? integer_invalid :
        !flow && !stack_op && !mr && legacy_bad;
    assign memory_instruction =
        integer_recognized ? integer_memory :
        stack_access ||
        (mr ? (load || store) : (is_load_ax || is_store_ax));
    // Validate each acquired byte before issuing the fetch. The IP wraps
    // between instructions, never between bytes of a single instruction.
    wire [16:0] fetch_offset = {1'b0,eip[15:0]} + {13'd0,byte_count};
    wire bad_fetch = need_more_bytes && fetch_offset > {1'b0,CS_LIMIT};
    wire bad_branch = flow_complete && !near_ret && outside_cs(destination);
    wire bad_return = response_accepted && near_ret && !mem_rsp_fault &&
                      outside_cs(mem_rsp_rdata);
    assign segment_violation = bad_fetch || bad_branch ||
        (memory_instruction && ({1'b0,offset} + 17'd1 > {1'b0,segment_limit}));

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

    assign mem_req_valid =
        !reset &&
        !stopped &&
        !outstanding &&
        !segment_violation &&
        ((need_more_bytes && byte_count < BUFFER_BYTES) || memory_instruction);

    assign mem_req_address =
        memory_instruction
        ? segment_base + {16'd0, offset}
        : fetch_physical_address + {28'd0, byte_count};

    assign mem_req_write =
        integer_recognized ? (integer_memory && rmw_pending) :
        push_word || (!stack_access && memory_instruction && (mr ? store : is_store_ax));

    assign mem_req_wdata =
        integer_recognized ? (rmw_pending ? rmw_result : 16'd0) :
        near_call ? fallthrough :
        stack_push ? gpr[stack_index][15:0] :
        mem_req_write ? (mr ? gpr[src][15:0] : rax[15:0]) : 16'h0000;

    assign mem_req_be =
        memory_instruction ? 2'b11 : 2'b01;

    assign request_accepted =
        mem_req_valid && mem_req_ready;

    assign response_accepted =
        !reset && outstanding && mem_rsp_valid;

    assign transaction_pending = outstanding;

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

            unsupported_instruction <= 1'b0;
            unsupported_byte <= 8'd0;

            fetch_fault <= 1'b0;
            data_fault <= 1'b0;
            segment_fault <= 1'b0;
            divide_error <= 1'b0;

            rmw_pending <= 1'b0;
            rmw_result <= 16'd0;
            rmw_flags <= 16'd0;
        end else if (!stopped) begin
            if (request_accepted)
                outstanding <= 1'b1;

            if (int_fault) begin
                outstanding <= 1'b0;
                divide_error <= 1'b1;

                rmw_pending <= 1'b0;
                rmw_result <= 16'd0;
                rmw_flags <= 16'd0;

            end else if (response_accepted) begin
                outstanding <= 1'b0;

                rmw_pending <= begin_rmw;

                rmw_result <=
                    begin_rmw ? integer_result : 16'd0;

                rmw_flags <=
                    begin_rmw ? integer_flags : 16'd0;

                if (mem_rsp_fault) begin
                    if (memory_instruction)
                        data_fault <= 1'b1;
                    else
                        fetch_fault <= 1'b1;
                end else if (bad_return) begin
                    segment_fault <= 1'b1;
                end else if (memory_instruction) begin
                    if (!begin_rmw) begin
                        instruction_bytes <= 48'd0;
                        byte_count <= 4'd0;
                    end
                end else begin
                    if (byte_count < BUFFER_BYTES) begin
                        instruction_bytes[{byte_count[2:0],3'b000} +: 8] <= mem_rsp_rdata[7:0];
                        byte_count <= byte_count + 4'd1;
                    end else begin
                        fetch_fault <= 1'b1;
                    end
                end
            end else if (execute_request) begin
                instruction_bytes <= 48'd0;
                byte_count <= 4'd0;
            end else if (!outstanding) begin
                if (unsupported_opcode || (need_more_bytes && byte_count == BUFFER_BYTES)) begin
                    unsupported_instruction <= 1'b1;

                    unsupported_byte <=
                        instruction_bytes[7:0];
                end else if (segment_violation) begin
                    segment_fault <= 1'b1;
                end
            end
        end
    end

endmodule
