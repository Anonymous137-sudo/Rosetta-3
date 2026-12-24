BITS 16
    mov sp,0xfff2
    push sp
    hlt
    times 16-($-$$) db 0x90
