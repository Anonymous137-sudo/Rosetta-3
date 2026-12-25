BITS 16
    mov sp,0x480
    mov ax,0xa100
    push ax
    mov ax,0x2222
    pop ax
    hlt
    times 16-($-$$) db 0x90
