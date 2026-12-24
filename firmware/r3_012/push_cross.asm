BITS 16
    mov sp,0x1001
    push sp
    hlt
    times 16-($-$$) db 0x90
