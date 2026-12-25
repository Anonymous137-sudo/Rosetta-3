package x86_integer16_pkg;
     typedef enum logic [4:0] {
        INT_ADD = 5'd0,
        INT_OR = 5'd1,
        INT_ADC = 5'd2,
        INT_SBB = 5'd3,
        INT_AND = 5'd4,
        INT_SUB = 5'd5,
        INT_XOR = 5'd6,
        INT_CMP = 5'd7,
        INT_TEST = 5'd8,
        INT_INC = 5'd9,
        INT_DEC = 5'd10,
        INT_NOT = 5'd11,
        INT_NEG = 5'd12,
        INT_MUL = 5'd13,
        INT_IMUL = 5'd14,
        INT_DIV = 5'd15,
        INT_IDIV = 5'd16,
        INT_ROL = 5'd20,
        INT_ROR = 5'd21,
        INT_RCL = 5'd22,
        INT_RCR = 5'd23,
        INT_SHL = 5'd24,
        INT_SHR = 5'd25,
        INT_SAR = 5'd27,

        INT_NONE = 5'd31      
     } integer_operation_t;

     localparam int FLAG_CF = 0;
     localparam int FLAG_PF = 2;
     localparam int FLAG_AF = 4;
     localparam int FLAG_ZF = 6;
     localparam int FLAG_SF = 7;
     localparam int FLAG_OF = 11;

     function automatic logic [15:0] update_szp(
        input logic [15:0] previous,
        input logic [15:0] value
     );

        logic [15:0] updated;

        begin
            updated = previous;
            updated[FLAG_SF] = value[15];
            updated[FLAG_ZF] = (value == 16'd0);
            updated[FLAG_PF] = ~(^value[7:0]);
            return updated;
        end
    endfunction
endpackage 
    