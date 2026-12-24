BITS 16
    mov sp,0x201
    pop sp
    hlt
    times 16-($-$$) db 0x90
