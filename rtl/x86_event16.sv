module x86_event16 #(
         parameter logic [31:0] IDTR_RESET_BASE = 32'h00000000,
         parameter logic [15:0] IDTR_RESET_LIMIT = 16'h03FF
)
(
    input logic     clk,
    input logic     reset,

    input logic load_idtr, load_ss,
    input logic [31:0] new_base,
    input logic [15:0] new_limit,
    input logic     boundary,
    input logic     ordinary_commit,
    input logic     stopped,

    input logic       irq_request,
    input logic [7:0] irq_vector,
    input logic       nmi_request,


    input logic       fault_request,
    input logic [7:0] fault_vector,

    input logic       software_request,
    input logic       software_trap,
    input logic [7:0] software_vector,
    input logic [15:0] software_return_ip,

    input  logic        iret_request,
    input  logic        sti_commit,

    input  logic [15:0] current_ip,
    input  logic [15:0] current_cs,
    input  logic [15:0] current_flags,
    input  logic [15:0] current_sp,

    input  logic [31:0] ss_base,
    input  logic [15:0] ss_limit,
    input  logic [15:0] cs_limit,

    output wire         request_valid,
    input  logic        request_ready,

    output logic [31:0] request_address,
    output logic        request_write,
    output logic [15:0] request_wdata,
    output wire [1:0]   request_be,

    input  logic        response_valid,
    input  logic        response_fault,
    input  logic [15:0] response_rdata,

    output wire         busy,
    output wire         transaction_pending,
    output wire         accept_event,

    output logic        irq_ack,
    output logic        nmi_ack,

    output logic        nmi_blocked,
    output logic        nmi_pending,
    output logic        interrupt_shadow, ss_shadow,

    output wire         entry_apply,
    output wire         iret_apply,

    output wire [15:0]  target_ip,
    output wire [15:0]  target_cs,
    output wire [15:0]  target_flags,
    output wire [15:0]  target_sp,

    output wire         retire_event_instruction,

    output logic [31:0] idtr_base,
    output logic [15:0] idtr_limit,

    output logic [2:0]  event_kind,
    output logic [7:0]  selected_vector,

    output logic [15:0] origin_ip,
    output logic [15:0] saved_ip,

    output wire [3:0]   delivery_state,

    output logic        entry_complete,
    output logic        iret_complete,

    output logic        delivery_failure,
    output logic [3:0]  failure_reason
);

    localparam logic [2:0]
        KIND_NONE = 3'd0,
        KIND_FAULT = 3'd1,
        KIND_TRAP = 3'd2,
        KIND_SOFTWARE = 3'd3,
        KIND_NMI = 3'd4,
        KIND_IRQ = 3'd5,
        KIND_IRET = 3'd6;

    localparam logic [3:0]
        FAIL_NONE = 4'd0,
        FAIL_IVT_LIMIT = 4'd1,
        FAIL_STACK_LIMIT = 4'd2,
        FAIL_VECTOR_READ = 4'd3,
        FAIL_FRAME_WRITE = 4'd4,
        FAIL_FRAME_READ = 4'd5,
        FAIL_TARGET = 4'd6,
        FAIL_ADDRESS = 4'd7;

    typedef enum logic [3:0] {
        IDLE = 4'd0,

        CHECK_ENTRY = 4'd1,
        READ_VECTOR_IP = 4'd2,
        READ_VECTOR_CS = 4'd3,

        PUSH_FLAGS = 4'd4,
        PUSH_CS = 4'd5,
        PUSH_IP = 4'd6,

        APPLY_ENTRY = 4'd7,

        CHECK_IRET = 4'd8,
        POP_IP = 4'd9,
        POP_CS = 4'd10,
        POP_FLAGS = 4'd11,

        APPLY_IRET = 4'd12,

        FAILED = 4'd13
    } event_state_t;

    event_state_t state;

    logic outstanding;

    logic irq_consumed;
    logic previous_nmi;

    logic [15:0] frame_sp;
    logic [15:0] frame_cs;
    logic [15:0] frame_flags;

    logic [15:0] handler_ip;
    logic [15:0] handler_cs;
    logic [15:0] restored_flags;

    wire nmi_edge =
        nmi_request && !previous_nmi;

    wire nmi_eligible =
        (nmi_pending || nmi_edge) &&
        !nmi_blocked && !ss_shadow;

    wire irq_eligible =
        irq_request &&
        !irq_consumed &&
        current_flags[9] &&
        !interrupt_shadow;

    wire synchronous_request =
        fault_request ||
        software_request ||
        iret_request;

    wire external_request =
        boundary &&
        (nmi_eligible || irq_eligible);

    assign accept_event =
        !reset &&
        !stopped &&
        state == IDLE &&
        (synchronous_request || external_request);

    assign busy = state != IDLE;

    assign transaction_pending = outstanding;

    assign delivery_state = state;

    wire [15:0] vector_offset =
        {6'd0, selected_vector, 2'b00};

    wire [16:0] vector_last =
        {1'b0, vector_offset} + 17'd3;

    wire [32:0] vector_address =
        {1'b0, idtr_base} +
        {17'd0, vector_offset};

    wire [32:0] vector_end =
        vector_address + 33'd3;

    wire [15:0] push_flags_offset =
        frame_sp - 16'd2;

    wire [15:0] push_cs_offset =
        frame_sp - 16'd4;

    wire [15:0] push_ip_offset =
        frame_sp - 16'd6;

    wire [15:0] pop_ip_offset =
        frame_sp;

    wire [15:0] pop_cs_offset =
        frame_sp + 16'd2;

    wire [15:0] pop_flags_offset =
        frame_sp + 16'd4;

    function automatic logic word_fits(
        input logic [15:0] offset,
        input logic [15:0] limit
    );
        logic [16:0] last_byte;

        begin
            last_byte = {1'b0, offset} + 17'd1;
            return last_byte <= {1'b0, limit};
        end
    endfunction

    function automatic logic physical_word_fits(
        input logic [31:0] base,
        input logic [15:0] offset
    );
        logic [32:0] last_byte;

        begin
            last_byte =
                {1'b0, base} +
                {17'd0, offset} +
                33'd1;

            return !last_byte[32];
        end
    endfunction

    function automatic logic stack_word_fits(
        input logic [15:0] offset
    );
        return
            word_fits(offset, ss_limit) &&
            physical_word_fits(ss_base, offset);
    endfunction

    wire entry_stack_valid =
        stack_word_fits(push_flags_offset) &&
        stack_word_fits(push_cs_offset) &&
        stack_word_fits(push_ip_offset);

    wire iret_stack_valid =
        stack_word_fits(pop_ip_offset) &&
        stack_word_fits(pop_cs_offset) &&
        stack_word_fits(pop_flags_offset);

    wire memory_state =
        state == READ_VECTOR_IP ||
        state == READ_VECTOR_CS ||
        state == PUSH_FLAGS ||
        state == PUSH_CS ||
        state == PUSH_IP ||
        state == POP_IP ||
        state == POP_CS ||
        state == POP_FLAGS;

    assign request_valid =
        !reset &&
        memory_state &&
        !outstanding &&
        !delivery_failure;

    assign request_be = 2'b11;

    wire request_accepted =
        request_valid && request_ready;

    wire response_accepted =
        !reset &&
        outstanding &&
        response_valid;

    always_comb begin
        request_address = 32'd0;
        request_write = 1'b0;
        request_wdata = 16'd0;

        case (state)

            READ_VECTOR_IP: begin
                request_address =
                    vector_address[31:0];
            end

            READ_VECTOR_CS: begin
                request_address =
                    vector_address[31:0] + 32'd2;
            end

            PUSH_FLAGS: begin
                request_address =
                    ss_base + {16'd0, push_flags_offset};

                request_write = 1'b1;
                request_wdata = frame_flags;
            end

            PUSH_CS: begin
                request_address =
                    ss_base + {16'd0, push_cs_offset};

                request_write = 1'b1;
                request_wdata = frame_cs;
            end

            PUSH_IP: begin
                request_address =
                    ss_base + {16'd0, push_ip_offset};

                request_write = 1'b1;
                request_wdata = saved_ip;
            end

            POP_IP: begin
                request_address =
                    ss_base + {16'd0, pop_ip_offset};
            end

            POP_CS: begin
                request_address =
                    ss_base + {16'd0, pop_cs_offset};
            end

            POP_FLAGS: begin
                request_address =
                    ss_base + {16'd0, pop_flags_offset};
            end

            default: begin
                request_address = 32'd0;
                request_write = 1'b0;
                request_wdata = 16'd0;
            end

        endcase
    end

    assign entry_apply =
        !reset && state == APPLY_ENTRY;

    assign iret_apply =
        !reset && state == APPLY_IRET;

    assign target_ip = handler_ip;
    assign target_cs = handler_cs;

    assign target_sp =
        state == APPLY_IRET
        ? frame_sp + 16'd6
        : frame_sp - 16'd6;

    assign target_flags =
        state == APPLY_IRET
        ? ((restored_flags & 16'h7FD5) | 16'h0002)
        : (frame_flags & 16'hFCFF);

    assign retire_event_instruction =
        iret_apply ||
        (
            entry_apply &&
            (
                event_kind == KIND_SOFTWARE ||
                event_kind == KIND_TRAP
            )
        );

    always_ff @(posedge clk) begin
        if (reset) begin
            state <= IDLE;

            outstanding <= 1'b0;

            irq_ack <= 1'b0;
            nmi_ack <= 1'b0;

            irq_consumed <= 1'b0;
            previous_nmi <= 1'b0;

            nmi_pending <= 1'b0;
            nmi_blocked <= 1'b0;
            interrupt_shadow <= 1'b0;
            ss_shadow <= 0;

            idtr_base <= IDTR_RESET_BASE;
            idtr_limit <= IDTR_RESET_LIMIT;

            event_kind <= KIND_NONE;
            selected_vector <= 8'd0;

            origin_ip <= 16'd0;
            saved_ip <= 16'd0;

            frame_sp <= 16'd0;
            frame_cs <= 16'd0;
            frame_flags <= 16'd0;

            handler_ip <= 16'd0;
            handler_cs <= 16'd0;
            restored_flags <= 16'd0;

            entry_complete <= 1'b0;
            iret_complete <= 1'b0;

            delivery_failure <= 1'b0;
            failure_reason <= FAIL_NONE;

        end else begin

            irq_ack <= 1'b0;
            nmi_ack <= 1'b0;

            entry_complete <= 1'b0;
            iret_complete <= 1'b0;

            previous_nmi <= nmi_request;

            if (!irq_request)
                irq_consumed <= 1'b0;

            if (nmi_edge)
                nmi_pending <= 1'b1;

            if (ordinary_commit || accept_event) ss_shadow <= 0;
            if (load_ss) ss_shadow <= 1;
            if (ordinary_commit)
                interrupt_shadow <= 1'b0;

            if (load_idtr) begin
                idtr_base <= new_base;
                idtr_limit <= new_limit;
            end
            if ((sti_commit && !current_flags[9]) || load_ss)
                interrupt_shadow <= 1'b1;

            if (request_accepted)
                outstanding <= 1'b1;

            if (response_accepted)
                outstanding <= 1'b0;

            case (state)

                IDLE: begin
                    if (accept_event) begin

                        origin_ip <= current_ip;
                        saved_ip <= current_ip;

                        frame_sp <= current_sp;
                        frame_cs <= current_cs;

                        frame_flags <=
                            (current_flags & 16'h7FD5) |
                            16'h0002;

                        interrupt_shadow <= 1'b0;

                        if (fault_request) begin

                            event_kind <= KIND_FAULT;

                            selected_vector <=
                                fault_vector;

                            state <= CHECK_ENTRY;

                        end else if (software_request) begin

                            event_kind <=
                                software_trap
                                ? KIND_TRAP
                                : KIND_SOFTWARE;

                            selected_vector <=
                                software_vector;

                            saved_ip <=
                                software_return_ip;

                            state <= CHECK_ENTRY;

                        end else if (iret_request) begin

                            event_kind <= KIND_IRET;
                            selected_vector <= 8'd0;

                            nmi_blocked <= 1'b0;

                            state <= CHECK_IRET;

                        end else if (nmi_eligible) begin

                            event_kind <= KIND_NMI;
                            selected_vector <= 8'd2;

                            nmi_ack <= 1'b1;
                            nmi_pending <= 1'b0;
                            nmi_blocked <= 1'b1;

                            state <= CHECK_ENTRY;

                        end else begin

                            event_kind <= KIND_IRQ;

                            selected_vector <=
                                irq_vector;

                            irq_ack <= 1'b1;
                            irq_consumed <= 1'b1;

                            state <= CHECK_ENTRY;

                        end
                    end
                end

                CHECK_ENTRY: begin

                    if (vector_last > {1'b0, idtr_limit}) begin

                        delivery_failure <= 1'b1;
                        failure_reason <= FAIL_IVT_LIMIT;
                        state <= FAILED;

                    end else if (vector_end[32]) begin

                        delivery_failure <= 1'b1;
                        failure_reason <= FAIL_ADDRESS;
                        state <= FAILED;

                    end else if (!entry_stack_valid) begin

                        delivery_failure <= 1'b1;
                        failure_reason <= FAIL_STACK_LIMIT;
                        state <= FAILED;

                    end else begin

                        state <= READ_VECTOR_IP;

                    end
                end

                READ_VECTOR_IP: begin
                    if (response_accepted) begin

                        if (response_fault) begin

                            delivery_failure <= 1'b1;
                            failure_reason <= FAIL_VECTOR_READ;
                            state <= FAILED;

                        end else begin

                            handler_ip <= response_rdata;
                            state <= READ_VECTOR_CS;

                        end
                    end
                end

                READ_VECTOR_CS: begin
                    if (response_accepted) begin

                        if (response_fault) begin

                            delivery_failure <= 1'b1;
                            failure_reason <= FAIL_VECTOR_READ;
                            state <= FAILED;

                        end else if (handler_ip > cs_limit) begin

                            delivery_failure <= 1'b1;
                            failure_reason <= FAIL_TARGET;
                            state <= FAILED;

                        end else begin

                            handler_cs <= response_rdata;
                            state <= PUSH_FLAGS;

                        end
                    end
                end

                PUSH_FLAGS,
                PUSH_CS,
                PUSH_IP: begin

                    if (response_accepted) begin

                        if (response_fault) begin

                            delivery_failure <= 1'b1;
                            failure_reason <= FAIL_FRAME_WRITE;
                            state <= FAILED;

                        end else begin

                            case (state)
                                PUSH_FLAGS:
                                    state <= PUSH_CS;

                                PUSH_CS:
                                    state <= PUSH_IP;

                                default:
                                    state <= APPLY_ENTRY;
                            endcase

                        end
                    end
                end

                APPLY_ENTRY: begin

                    entry_complete <= 1'b1;
                    state <= IDLE;

                end

                CHECK_IRET: begin

                    if (!iret_stack_valid) begin

                        delivery_failure <= 1'b1;
                        failure_reason <= FAIL_STACK_LIMIT;
                        state <= FAILED;

                    end else begin

                        state <= POP_IP;

                    end
                end

                POP_IP,
                POP_CS,
                POP_FLAGS: begin

                    if (response_accepted) begin

                        if (response_fault) begin

                            delivery_failure <= 1'b1;
                            failure_reason <= FAIL_FRAME_READ;
                            state <= FAILED;

                        end else begin

                            case (state)

                                POP_IP: begin
                                    handler_ip <= response_rdata;
                                    state <= POP_CS;
                                end

                                POP_CS: begin
                                    handler_cs <= response_rdata;
                                    state <= POP_FLAGS;
                                end

                                default: begin

                                    restored_flags <=
                                        response_rdata;

                                    if (handler_ip > cs_limit) begin

                                        delivery_failure <= 1'b1;
                                        failure_reason <= FAIL_TARGET;
                                        state <= FAILED;

                                    end else begin

                                        state <= APPLY_IRET;

                                    end
                                end

                            endcase

                        end
                    end
                end

                APPLY_IRET: begin

                    iret_complete <= 1'b1;
                    state <= IDLE;

                end

                FAILED: begin
                    outstanding <= 1'b0;
                end

                default: begin
                    delivery_failure <= 1'b1;
                    failure_reason <= FAIL_ADDRESS;
                    outstanding <= 1'b0;
                    state <= FAILED;
                end

            endcase

        end
    end

endmodule
