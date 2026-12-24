bits 16

    mov bp, 0x0311
    mov dx, 0x1357
    mov [bp-16], dx
    mov si, [bp-16]
    hlt
    times 16 - ($ - $$) db 0x90
