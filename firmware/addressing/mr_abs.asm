bits 16

    mov cx, 0x2468
    mov [0x0303], cx
    mov di, [0x0303]
    hlt
    times 16 - ($ - $$) db 0x90
