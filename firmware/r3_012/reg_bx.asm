BITS 16
    mov sp,0x480
    mov bx,0xa103
    push bx
    mov bx,0x2222
    pop bx
    hlt
    times 16-($-$$) db 0x90
