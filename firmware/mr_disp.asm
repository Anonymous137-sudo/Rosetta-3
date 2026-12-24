bits 16

    mov bx, 0xF000
    mov cx, 0xCAFE
    mov [bx+0x1234], cx
    mov di, [bx+0x1234]
    hlt
    times 16 - ($ - $$) db 0x90
