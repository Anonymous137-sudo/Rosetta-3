module x86_reset_rom #(
    parameter string ROM_FILE = "reset_rom.hex"
) (
    input  logic [31:0] physical_address,
    output logic        rom_valid,
    output logic [7:0]  rom_data
);

    logic [7:0] rom [0:15];

    initial begin
        $readmemh(ROM_FILE, rom);
    end

    assign rom_valid = physical_address[31:4] == 28'hFFF_FFFF;
    assign rom_data  = rom_valid ? rom[physical_address[3:0]] : 8'h00;

endmodule
