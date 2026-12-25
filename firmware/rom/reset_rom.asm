bits 16

    mov ax, 0x1234
    hlt

    times 16 - ($ - $$) db 0x90
