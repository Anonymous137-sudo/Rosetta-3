module x86_modrm16 (
    input wire [31:0] bytes,
    input wire [3:0] count,
    output wire recognized,
    output wire complete,
    output wire [3:0] length,
    output wire [1:0] mode,
    output wire [2:0] reg_index, rm_index,
    output wire [2:0] source_index, destination_index,
    output wire [15:0] displacement,
    output wire direct_offset, reg_move, load, store
);
    wire reverse = bytes[7:0] == 8'h8B;
    assign recognized = count != 0 && (reverse || bytes[7:0] == 8'h89);
    assign mode = bytes[15:14];
    assign reg_index = bytes[13:11];
    assign rm_index = bytes[10:8];
    assign direct_offset = mode == 0 && rm_index == 6;
    // Length and displacement are meaningful only after the second byte.
    assign length = (count < 2 || !recognized) ? 4'd0 :
                    (direct_offset || mode == 2) ? 4'd4 :
                    mode == 1 ? 4'd3 : 4'd2;
    assign complete = recognized && length != 0 && count == length;
    assign displacement = mode == 1 ? {{8{bytes[23]}},bytes[23:16]} :
                          (direct_offset || mode == 2) ? bytes[31:16] : 16'd0;
    assign source_index = reverse ? rm_index : reg_index;
    assign destination_index = reverse ? reg_index : rm_index;
    assign reg_move = complete && mode == 3;
    assign load = complete && mode != 3 && reverse;
    assign store = complete && mode != 3 && !reverse;
endmodule
