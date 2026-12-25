module x86_flow16 (
    input wire [23:0] bytes,
    input wire [3:0] count,
    input wire [15:0] ip, flags,
    output wire recognized, complete, is_call, is_ret, taken,
    output wire [3:0] size,
    output wire [15:0] fallthrough, target, cleanup
);
    wire [7:0] op = bytes[7:0];
    wire jcc = op[7:4] == 4'h7;
    wire short_form = jcc || op == 8'hEB;
    wire ret_imm = op == 8'hC2;
    wire valid_op = short_form || op == 8'hE9 || op == 8'hE8 ||
                    ret_imm || op == 8'hC3;
    assign recognized = count != 0 && valid_op;
    assign size = !recognized ? 4'd0 :
                  short_form ? 4'd2 : op == 8'hC3 ? 4'd1 : 4'd3;
    assign complete = recognized && count == size;
    assign is_call = complete && op == 8'hE8;
    assign is_ret = complete && (ret_imm || op == 8'hC3);
    assign cleanup = complete && ret_imm ? bytes[23:8] : 16'd0;

    logic even_condition;
    always_comb begin
        case (op[3:1])
            3'd0: even_condition = flags[11];
            3'd1: even_condition = flags[0];
            3'd2: even_condition = flags[6];
            3'd3: even_condition = flags[0] || flags[6];
            3'd4: even_condition = flags[7];
            3'd5: even_condition = flags[2];
            3'd6: even_condition = flags[7] != flags[11];
            3'd7: even_condition = flags[6] || (flags[7] != flags[11]);
            default: even_condition = 1'b0;
        endcase
    end
    assign taken = complete && (!jcc || (even_condition ^ op[0]));
    assign fallthrough = ip + {12'd0,size};
    // rel16 already has the width of the modular adder.
    wire [15:0] delta = short_form ? {{8{bytes[15]}},bytes[15:8]} : bytes[23:8];
    // RET obtains its actual target only from the qualified read response.
    assign target = taken && !is_ret ? fallthrough + delta : fallthrough;
endmodule
