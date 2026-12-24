bits 16

    mov bp, 0xFFFF
    mov cx, [bp]
    hlt
    times 16 - ($ - $$) db 0x90
