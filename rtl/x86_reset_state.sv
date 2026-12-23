module x86_reset_state (
    input  logic        clk,
    input  logic        reset,
    output logic [15:0] cs_selector,
    output logic [31:0] cs_base,
    output logic [31:0] eip,
    output logic [31:0] fetch_physical_address
);

    always_ff @(posedge clk) begin
        if (reset) begin
            cs_selector <= 16'hF000;
            cs_base     <= 32'hFFFF_0000;
            eip         <= 32'h0000_FFF0;
        end
    end

    // At hardware reset, paging is disabled.
    assign fetch_physical_address = cs_base + eip;

endmodule
