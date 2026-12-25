bits 16

    mov bx, 0x0FFF
    mov dx, [bx]
    hlt
    times 16 - ($ - $$) db 0x90
