BITS 16
    mov sp,0x480
    mov dx,0xa102
    push dx
    mov dx,0x2222
    pop dx
    hlt
    times 16-($-$$) db 0x90
