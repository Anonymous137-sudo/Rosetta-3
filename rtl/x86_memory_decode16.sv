module x86_memory_decode16 (
    input  logic [23:0] instruction_bytes,
    input  logic [1:0]  byte_count,

    output wire         decoded,
    output wire         need_more_bytes,
    output wire         unsupported_opcode,

    output wire         is_load_ax,
    output wire         is_store_ax,
    output wire [15:0]  memory_offset
);

    wire legacy_decoded;
    wire legacy_need_more;
    wire legacy_unsupported;

    wire load_opcode;
    wire store_opcode;
    wire memory_opcode;
    wire memory_complete;

    assign load_opcode =
        byte_count != 2'd0 &&
        instruction_bytes[7:0] == 8'hA1;

    assign store_opcode =
        byte_count != 2'd0 &&
        instruction_bytes[7:0] == 8'hA3;

    assign memory_opcode = load_opcode || store_opcode;

    assign memory_complete =
        memory_opcode && byte_count == 2'd3;

    x86_decode16 legacy_decoder (
        .instruction_bytes(instruction_bytes),
        .byte_count(byte_count),
        .decoded(legacy_decoded),
        .is_mov_r16_imm16(),
        .is_add_ax_imm16(),
        .is_sub_ax_imm16(),
        .is_hlt(),
        .need_more_bytes(legacy_need_more),
        .unsupported_opcode(legacy_unsupported),
        .instruction_length(),
        .immediate(),
        .destination_register()
    );

    assign decoded =
        memory_opcode ? memory_complete : legacy_decoded;

    assign need_more_bytes =
        memory_opcode ? !memory_complete : legacy_need_more;

    assign unsupported_opcode =
        memory_opcode ? 1'b0 : legacy_unsupported;

    assign is_load_ax =
        memory_complete && load_opcode;

    assign is_store_ax =
        memory_complete && store_opcode;

    assign memory_offset =
        memory_complete ? instruction_bytes[23:8] : 16'h0000;

endmodule