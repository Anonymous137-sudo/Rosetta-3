BITS 16
    mov sp,1
    push sp
    hlt
    times 16-($-$$) db 0x90
