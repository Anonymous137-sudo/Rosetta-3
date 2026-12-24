BITS 16
    mov sp,0x3457
    push sp
    pop bx
    hlt
    times 16-($-$$) db 0x90
