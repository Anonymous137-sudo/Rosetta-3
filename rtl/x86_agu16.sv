module x86_agu16 (
    input wire [2:0] rm_index,
    input wire direct_offset,
    input wire [15:0] bx, bp, si, di, displacement,
    output logic [15:0] effective_offset,
    output logic uses_ss
);
    logic [15:0] first, second;
    always_comb begin
        first = 16'd0;
        second = 16'd0;
        uses_ss = 1'b0;
        case (rm_index)
            3'd0: begin first=bx; second=si; end
            3'd1: begin first=bx; second=di; end
            3'd2: begin first=bp; second=si; uses_ss=1'b1; end
            3'd3: begin first=bp; second=di; uses_ss=1'b1; end
            3'd4: first=si;
            3'd5: first=di;
            3'd6: if (!direct_offset) begin first=bp; uses_ss=1'b1; end
            3'd7: first=bx;
        endcase
        // Truncation here is architectural. Check the last lane separately.
        effective_offset = first + second + displacement;
    end
endmodule
