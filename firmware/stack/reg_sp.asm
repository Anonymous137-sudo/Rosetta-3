BITS 16
    mov sp,0x480
    push sp
    pop sp
    hlt
    times 16-($-$$) db 0x90
