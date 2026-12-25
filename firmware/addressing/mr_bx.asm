bits 16

    mov bx, 0x0300
    mov cx, 0xBEEF
    mov [bx+1], cx
    mov dx, [bx+1]
    hlt
    times 16 - ($ - $$) db 0x90
