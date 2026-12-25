module x86_retire16 #(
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
    input  logic              clk,
    input  logic              reset,

    input logic system_apply,
    input system_pkg::update_t change,
    input  logic              event_apply,
    input  logic              event_retire,

    input  logic [15:0]       event_ip,
    input  logic [15:0]       event_cs,
    input  logic [15:0]       event_sp,
    input  logic [15:0]       event_flags,

    input  logic              control_commit,
    input  logic [15:0]       control_flags,
    input  logic [3:0]        control_length,

    input  logic              integer_commit,
    input  logic              integer_write_result,
    input  logic              integer_write_pair,
    input  logic [2:0]        integer_destination,
    input  logic [15:0]       integer_result,
    input  logic [15:0]       integer_result_high,
    input  logic [15:0]       integer_flags,
    input  logic [3:0]        integer_length,

    input  logic              execute_request,
    input  logic [23:0]       instruction_bytes,
    input  logic [1:0]        byte_count,

    input  logic              reg_move,
    input  logic [2:0]        move_source, move_destination,
    input  logic [3:0]        move_length,
    input  logic              redirect,
    input  logic [15:0]       redirect_ip,
    input  logic              stack_op,
    input  logic [15:0]       next_sp,
    input  logic              memory_complete,
    input  logic              memory_load,
    input  logic [15:0]       memory_rdata,

    output wire [63:0]        rax,
    output wire [7:0][63:0]   gpr,

    output logic [31:0]       eip,
    output logic [15:0]       flags,

    output logic [15:0]       cs_selector,
    output logic [31:0]       cs_base,

    output logic [15:0]       ds_selector,
    output logic [31:0]       ds_base,
    output logic [15:0] ds_limit, ss_selector, ss_limit,
    output logic [31:0] ss_base,

    output wire [31:0]        fetch_physical_address,
    output logic              halted,
    output logic              commit_pulse
);

    import x86_alu16_pkg::*;

    localparam logic [15:0] ARITHMETIC_FLAGS_MASK = 16'h08D5;
    localparam logic [15:0] LOGICAL_FLAGS_MASK = 16'h08C5;

    logic [63:0] registers [0:7];

    logic decoded;
    logic is_mov;
    logic is_hlt;

    logic [1:0] instruction_length;
    logic [15:0] immediate;
    logic [2:0] destination_register;

    logic [15:0] alu_result;
    logic [15:0] alu_flags;

    alu_operation_t operation;

    wire arithmetic =
        operation == ALU_ADD ||
        operation == ALU_SUB;

    wire [15:0] flags_write_mask =
        arithmetic
        ? ARITHMETIC_FLAGS_MASK
        : LOGICAL_FLAGS_MASK;

    x86_decode16_operation decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),

        .decoded(decoded),
        .is_mov_r16_imm16(is_mov),
        .is_hlt(is_hlt),

        .need_more_bytes(),
        .unsupported_opcode(),

        .instruction_length(instruction_length),
        .immediate(immediate),
        .destination_register(destination_register),

        .operation(operation)
    );

    x86_alu16 alu (
        .lhs(registers[0][15:0]),
        .rhs(immediate),
        .operation(operation),
        .result(alu_result),
        .result_flags(alu_flags)
    );

    always_ff @(posedge clk) begin
        if (reset) begin
            for (int index = 0; index < 8; index++) begin
                registers[index] <= GPR_RESET_BANK[index];
            end

            eip <= 32'h0000_FFF0;
            flags <= FLAGS_RESET_VALUE;

            cs_selector <= 16'hF000;
            cs_base <= 32'hFFFF_0000;

            ss_selector <= SS_RESET_SELECTOR;
            ss_base <= SS_RESET_BASE;
            ss_limit <= SS_RESET_LIMIT;
            ds_limit <= DS_RESET_LIMIT;
            ds_selector <= DS_RESET_SELECTOR;
            ds_base <= {12'd0, DS_RESET_SELECTOR, 4'd0};

            halted <= 1'b0;
            commit_pulse <= 1'b0;
                end else begin
            commit_pulse <= 1'b0;

            if (system_apply) begin
                commit_pulse <= 1;
                eip <= change.ip;
                flags <= change.flags;
                halted <= change.stop;
                if (change.wr) begin
                    if (change.wide) registers[change.dst][31:0] <= change.data;
                    else registers[change.dst][15:0] <= change.data[15:0];
                end
                if (change.segment) case (change.index)
                    1: begin
                        cs_selector <= change.cache.selector;
                        cs_base <= change.cache.base_addr;
                    end
                    2: begin
                        ss_selector <= change.cache.selector;
                        ss_base <= change.cache.base_addr;
                        ss_limit <= change.cache.limit[15:0];
                    end
                    3: begin
                        ds_selector <= change.cache.selector;
                        ds_base <= change.cache.base_addr;
                        ds_limit <= change.cache.limit[15:0];
                    end
                    default: ;
                endcase
            end else if (event_apply) begin

                registers[4][15:0] <= event_sp;

                eip <= {16'd0, event_ip};

                cs_selector <= event_cs;

                cs_base <= {
                    12'd0,
                    event_cs,
                    4'd0
                };

                flags <= event_flags;

                halted <= 1'b0;

                commit_pulse <= event_retire;

            end else if (!halted) begin

                if (control_commit) begin

                    flags <= control_flags;

                    eip <= {
                        16'd0,
                        (
                            eip[15:0] +
                            {12'd0, control_length}
                        )
                    };

                    commit_pulse <= 1'b1;

                end else if (integer_commit) begin
                    if (integer_write_pair) begin
                        registers[0][15:0] <= integer_result;
                        registers[2][15:0] <= integer_result_high;
                    end else if (integer_write_result) begin
                        registers[integer_destination][15:0]
                            <= integer_result;
                    end

                    flags <= integer_flags;

                    eip <= {
                        16'd0,
                        (eip[15:0] + {12'd0, integer_length})
                    };

                    commit_pulse <= 1'b1;
                end else if (redirect && (execute_request || memory_complete)) begin
                    // Only CALL and RET reach this arm via memory_complete.
                    if (memory_complete)
                        registers[4][15:0] <= next_sp;
                    eip <= {16'd0,redirect_ip};
                    commit_pulse <= 1'b1;
                end else if (memory_complete) begin
                    // POP SP uses the ordinary load port exclusively.
                    if (stack_op && !(memory_load && move_destination == 3'd4))
                        registers[4][15:0] <= next_sp;
                    if (memory_load)
                        registers[move_destination][15:0] <= memory_rdata;

                    eip <= {16'd0, (eip[15:0] + {12'd0,move_length})};

                    commit_pulse <= 1'b1;
                end else if (execute_request && reg_move) begin
                    registers[move_destination][15:0] <= registers[move_source][15:0];
                    eip <= {16'd0, (eip[15:0] + {12'd0,move_length})};
                    commit_pulse <= 1'b1;
                end else if (execute_request && decoded) begin
                    eip <= {16'd0, (eip[15:0] + {14'd0,instruction_length})};

                    commit_pulse <= 1'b1;

                    if (is_mov) begin
                        registers[destination_register][15:0]
                            <= immediate;
                    end else if (operation != ALU_NONE) begin
                        if (operation != ALU_TEST)
                            registers[0][15:0] <= alu_result;

                        flags <=
                            (flags & ~flags_write_mask) |
                            (alu_flags & flags_write_mask);
                    end else if (is_hlt) begin
                        halted <= 1'b1;
                    end
                end
            end
        end
    end

    for (genvar index = 0; index < 8; index++) begin : expose_gpr
        assign gpr[index] = registers[index];
    end

    assign rax = registers[0];

    assign fetch_physical_address =
        cs_base + eip;

endmodule
