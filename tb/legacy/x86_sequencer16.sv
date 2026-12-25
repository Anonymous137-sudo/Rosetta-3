module x86_sequencer16 #(parameter string ROM_FILE = "reset_rom.hex")(
    input  logic        clk,
    input  logic        reset,
    output wire  [63:0] rax,
    output wire  [31:0] eip,
    output wire  [15:0] cs_selector,
    output wire  [31:0] cs_base,
    output wire  [31:0] fetch_physical_address,
    output logic        commit_pulse,
    output logic        unsupported_instruction,
    output logic [7:0]  unsupported_byte,
    output logic        fetch_fault,
    output wire         halted,
    output wire [15:0]  flags
);

    logic [23:0] instruction_bytes;
    logic [1:0]  byte_count;
    logic [31:0] rom_address;
    logic        rom_valid;
    logic [7:0]  rom_data;
    logic        decoded;
    logic        need_more_bytes;
    logic        unsupported_opcode;
    logic        execute_request;

    assign rom_address = fetch_physical_address + {30'b0, byte_count};

    x86_reset_rom #(.ROM_FILE(ROM_FILE)) rom (
        .physical_address(rom_address),
        .rom_valid(rom_valid),
        .rom_data(rom_data)
    );

    x86_decode16 acquisition_decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(decoded),
        .need_more_bytes(need_more_bytes),
        .unsupported_opcode(unsupported_opcode),
        .instruction_length(),
        .immediate(),
        .is_mov_r16_imm16(),
        .is_add_ax_imm16(),
        .is_sub_ax_imm16(),
        .is_hlt(),
        .destination_register()
    );

    assign execute_request =
        !reset && !halted && !unsupported_instruction && !fetch_fault && decoded;

    x86_execute16 execution (
        .clk(clk),
        .reset(reset),
        .execute_request(execute_request),
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .rax(rax),
        .eip(eip),
        .cs_selector(cs_selector),
        .cs_base(cs_base),
        .fetch_physical_address(fetch_physical_address),
        .halted(halted),
        .gpr(),
        .flags(flags)
    );

    always_ff @(posedge clk) begin
        if (reset) begin
            instruction_bytes       <= 24'h00_00_00;
            byte_count              <= 2'd0;
            commit_pulse            <= 1'b0;
            unsupported_instruction <= 1'b0;
            unsupported_byte        <= 8'h00;
            fetch_fault             <= 1'b0;
        end else begin
            commit_pulse <= execute_request;

            if (execute_request) begin
                instruction_bytes <= 24'h00_00_00;
                byte_count        <= 2'd0;
            end else if (!halted && !unsupported_instruction && !fetch_fault) begin
                if (unsupported_opcode) begin
                    unsupported_instruction <= 1'b1;
                    unsupported_byte        <= instruction_bytes[7:0];
                end else if (need_more_bytes) begin
                    if (rom_valid) begin
                        instruction_bytes[{byte_count, 3'b000} +: 8] <= rom_data;
                        byte_count <= byte_count + 2'd1;
                    end else begin
                        fetch_fault <= 1'b1;
                    end
                end
            end
        end
    end

endmodule
