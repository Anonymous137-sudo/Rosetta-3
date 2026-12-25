`timescale 1ns/1ps

module x86_reset_rom_tb;
    logic clk = 1'b0;
    logic reset = 1'b1;
    logic use_probe_address = 1'b0;
    logic [31:0] probe_address = 32'h0000_0000;

    wire [31:0] reset_fetch_address;
    wire [31:0] rom_address;
    wire        rom_valid;
    wire [7:0]  rom_data;

    x86_reset_state reset_state (
        .clk(clk),
        .reset(reset),
        .cs_selector(),
        .cs_base(),
        .eip(),
        .fetch_physical_address(reset_fetch_address)
    );

    assign rom_address = use_probe_address
                       ? probe_address
                       : reset_fetch_address;

    x86_reset_rom reset_rom (
        .physical_address(rom_address),
        .rom_valid(rom_valid),
        .rom_data(rom_data)
    );

    always #5 clk = ~clk;

    task automatic expect_rom_response(
        input logic       expected_valid,
        input logic [7:0] expected_data
    );
        if (rom_valid !== expected_valid || rom_data !== expected_data) begin
            $fatal(1,
                   "Address %08h: expected valid=%b data=%02h, got valid=%b data=%02h",
                   rom_address, expected_valid, expected_data, rom_valid, rom_data);
        end
    endtask

    task automatic probe_rom(
        input logic [31:0] address,
        input logic        expected_valid,
        input logic [7:0]  expected_data
    );
        probe_address = address;
        #1;
        expect_rom_response(expected_valid, expected_data);
    endtask

    initial begin
        @(negedge clk);
        reset = 1'b0;

        if (reset_fetch_address !== 32'hFFFF_FFF0)
            $fatal(1, "Reset fetch address expected FFFFFFF0, got %08h",
                   reset_fetch_address);

        expect_rom_response(1'b1, 8'hB8);

        use_probe_address = 1'b1;
        probe_rom(32'hFFFF_FFF1, 1'b1, 8'h34);
        probe_rom(32'hFFFF_FFF2, 1'b1, 8'h12);
        probe_rom(32'hFFFF_FFF3, 1'b1, 8'hF4);

        for (int unsigned offset = 4; offset < 16; offset++) begin
            probe_rom(32'hFFFF_FFF0 + offset, 1'b1, 8'h90);
        end

        probe_rom(32'hFFFF_FFEF, 1'b0, 8'h00);
        probe_rom(32'h000F_FFF0, 1'b0, 8'h00);

        $display("R3-002 PASS (reset byte B8 at FFFFFFF0, 18 ROM reads checked)");
        $finish;
    end
endmodule
