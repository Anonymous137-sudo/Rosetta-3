bits 16

    mov ax, [0xFFFF]
    hlt

    times 16 - ($ - $$) db 0x90