BITS 16
    mov sp,0x480
    mov cx,0xa101
    push cx
    mov cx,0x2222
    pop cx
    hlt
    times 16-($-$$) db 0x90
