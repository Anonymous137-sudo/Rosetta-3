bits 16

    mov bx, 0x0FFF
    mov dx, 0xCAFE
    mov [bx], dx
    hlt
    times 16 - ($ - $$) db 0x90
