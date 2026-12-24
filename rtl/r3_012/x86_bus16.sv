module x86_bus16 #(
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

    output wire         transaction_pending
);

    logic [31:0] instruction_bytes;
    logic [3:0] byte_count;
    localparam logic [3:0] BUFFER_BYTES = 4'd4;
    wire [1:0] legacy_count = byte_count > 3 ? 2'd3 : byte_count[1:0];
    wire legacy_decoded, legacy_more, legacy_bad;
    wire mr, complete, reg_move, load, store, direct_offset, uses_ss;
    wire [2:0] rm_index, src, dst;
    wire [3:0] length;
    wire [15:0] displacement, ea;

    // One-byte opcodes. The bus holds both opcode and source state
    // until the response edge, so no second SP or operand latch is needed.
    wire stack_op = byte_count == 4'd1 && instruction_bytes[7:4] == 4'h5;
    wire stack_pop = stack_op && instruction_bytes[3];
    wire stack_push = stack_op && !instruction_bytes[3];
    wire [2:0] stack_index = instruction_bytes[2:0];
    wire [15:0] next_sp = rsp[15:0] + (stack_pop ? 16'd2 : 16'hFFFE);
    wire [15:0] stack_offset = stack_push ? next_sp : rsp[15:0];
    wire use_stack = stack_op || (mr && uses_ss);
    wire [31:0] segment_base = use_stack ? ss_base : ds_base;
    wire [15:0] segment_limit = use_stack ? ss_limit : ds_limit;

    logic outstanding;

    wire decoded;
    wire need_more_bytes;
    wire unsupported_opcode;

    wire is_load_ax;
    wire is_store_ax;

    wire [15:0] memory_offset;
    wire [15:0] offset = stack_op ? stack_offset : (mr ? ea : memory_offset);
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
        segment_fault;

    x86_modrm16 modrm (
        .bytes(instruction_bytes), .count(byte_count), .recognized(mr),
        .complete(complete), .length(length), .mode(), .reg_index(),
        .rm_index(rm_index), .source_index(src), .destination_index(dst),
        .displacement(displacement), .direct_offset(direct_offset),
        .reg_move(reg_move), .load(load), .store(store)
    );

    x86_agu16 agu (
        .rm_index(rm_index), .direct_offset(direct_offset),
        .bx(rbx[15:0]), .bp(rbp[15:0]), .si(rsi[15:0]), .di(rdi[15:0]),
        .displacement(displacement), .effective_offset(ea), .uses_ss(uses_ss)
    );

    assign decoded = stack_op || (mr ? complete : legacy_decoded);
    assign need_more_bytes = !stack_op && (mr ? !complete : legacy_more);
    assign unsupported_opcode = !stack_op && !mr && legacy_bad;
    assign memory_instruction = stack_op ||
        (mr ? (load || store) : (is_load_ax || is_store_ax));
    assign segment_violation = memory_instruction &&
        ({1'b0,offset} + 17'd1 > {1'b0,segment_limit});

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
        stack_push || (!stack_op && memory_instruction && (mr ? store : is_store_ax));

    assign mem_req_wdata =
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
        decoded &&
        !memory_instruction;

    // Instruction bytes and byte_count remain stable
    // throughout an outstanding transaction.
    assign memory_complete =
        response_accepted &&
        memory_instruction &&
        !mem_rsp_fault &&
        !stopped;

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

        .execute_request(execute_request),
        .instruction_bytes(instruction_bytes[23:0]),
        .byte_count(legacy_count),

        .memory_complete(memory_complete),
        .stack_op(stack_op), .next_sp(next_sp),
        .memory_load(stack_op ? stack_pop : (mr ? load : is_load_ax)),
        .reg_move(reg_move), .move_source(src),
        .move_destination(stack_op ? stack_index : (mr ? dst : 3'd0)),
        .move_length(stack_op ? 4'd1 : (mr ? length : 4'd3)),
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
            instruction_bytes <= 32'd0;
            byte_count <= 4'd0;

            outstanding <= 1'b0;

            unsupported_instruction <= 1'b0;
            unsupported_byte <= 8'd0;

            fetch_fault <= 1'b0;
            data_fault <= 1'b0;
            segment_fault <= 1'b0;
        end else if (!stopped) begin
            if (request_accepted)
                outstanding <= 1'b1;

            if (response_accepted) begin
                outstanding <= 1'b0;

                if (mem_rsp_fault) begin
                    if (memory_instruction)
                        data_fault <= 1'b1;
                    else
                        fetch_fault <= 1'b1;
                end else if (memory_instruction) begin
                    instruction_bytes <= 32'd0;
                    byte_count <= 4'd0;
                end else begin
                    if (byte_count < BUFFER_BYTES) begin
                        instruction_bytes[{byte_count[1:0],3'b000} +: 8] <= mem_rsp_rdata[7:0];
                        byte_count <= byte_count + 4'd1;
                    end else begin
                        fetch_fault <= 1'b1;
                    end
                end
            end else if (execute_request) begin
                instruction_bytes <= 32'd0;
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
