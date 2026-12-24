module x86_bus16 #(
    parameter logic [63:0] GPR_RESET_VALUE = 64'd0,
    parameter logic [15:0] FLAGS_RESET_VALUE = 16'h0002,
    parameter logic [15:0] DS_RESET_SELECTOR = 16'h0000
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

    logic [23:0] instruction_bytes;
    logic [1:0] byte_count;

    logic outstanding;
    logic outstanding_data;
    logic outstanding_load;

    wire decoded;
    wire need_more_bytes;
    wire unsupported_opcode;

    wire is_load_ax;
    wire is_store_ax;
    wire [15:0] memory_offset;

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

    assign memory_instruction =
        is_load_ax || is_store_ax;

    assign segment_violation =
        memory_instruction &&
        memory_offset == 16'hFFFF;

    x86_memory_decode16 acquisition_decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .need_more_bytes(need_more_bytes),
        .unsupported_opcode(unsupported_opcode),
        .is_load_ax(is_load_ax),
        .is_store_ax(is_store_ax),
        .memory_offset(memory_offset)
    );

    assign mem_req_valid =
        !reset &&
        !stopped &&
        !outstanding &&
        !segment_violation &&
        (need_more_bytes || memory_instruction);

    assign mem_req_address =
        memory_instruction
        ? ds_base + {16'd0, memory_offset}
        : fetch_physical_address + {30'd0, byte_count};

    assign mem_req_write =
        memory_instruction && is_store_ax;

    assign mem_req_wdata =
        mem_req_write ? rax[15:0] : 16'h0000;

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

    assign memory_complete =
        response_accepted &&
        outstanding_data &&
        !mem_rsp_fault &&
        !stopped;

    x86_retire16 #(
        .GPR_RESET_VALUE(GPR_RESET_VALUE),
        .FLAGS_RESET_VALUE(FLAGS_RESET_VALUE),
        .DS_RESET_SELECTOR(DS_RESET_SELECTOR)
    ) execution (
        .clk(clk),
        .reset(reset),

        .execute_request(execute_request),
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),

        .memory_complete(memory_complete),
        .memory_load(outstanding_load),
        .memory_rdata(mem_rsp_rdata),

        .rax(rax),
        .gpr(gpr),

        .eip(eip),
        .flags(flags),

        .cs_selector(cs_selector),
        .cs_base(cs_base),

        .ds_selector(ds_selector),
        .ds_base(ds_base),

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
            instruction_bytes <= 24'd0;
            byte_count <= 2'd0;

            outstanding <= 1'b0;
            outstanding_data <= 1'b0;
            outstanding_load <= 1'b0;

            unsupported_instruction <= 1'b0;
            unsupported_byte <= 8'd0;

            fetch_fault <= 1'b0;
            data_fault <= 1'b0;
            segment_fault <= 1'b0;
        end else if (!stopped) begin
            if (request_accepted) begin
                outstanding <= 1'b1;
                outstanding_data <= memory_instruction;
                outstanding_load <= is_load_ax;
            end

            if (response_accepted) begin
                outstanding <= 1'b0;
                outstanding_data <= 1'b0;
                outstanding_load <= 1'b0;

                if (mem_rsp_fault) begin
                    if (outstanding_data)
                        data_fault <= 1'b1;
                    else
                        fetch_fault <= 1'b1;
                end else if (outstanding_data) begin
                    instruction_bytes <= 24'd0;
                    byte_count <= 2'd0;
                end else begin
                    case (byte_count)
                        2'd0:
                            instruction_bytes[7:0]
                                <= mem_rsp_rdata[7:0];

                        2'd1:
                            instruction_bytes[15:8]
                                <= mem_rsp_rdata[7:0];

                        2'd2:
                            instruction_bytes[23:16]
                                <= mem_rsp_rdata[7:0];

                        default:
                            fetch_fault <= 1'b1;
                    endcase

                    if (byte_count < 2'd3)
                        byte_count <= byte_count + 2'd1;
                end
            end else if (execute_request) begin
                instruction_bytes <= 24'd0;
                byte_count <= 2'd0;
            end else if (!outstanding) begin
                if (unsupported_opcode) begin
                    unsupported_instruction <= 1'b1;
                    unsupported_byte <= instruction_bytes[7:0];
                end else if (segment_violation) begin
                    segment_fault <= 1'b1;
                end
            end
        end
    end

endmodule
