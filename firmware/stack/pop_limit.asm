BITS 16
    mov sp,0xffff
    pop cx
    hlt
    times 16-($-$$) db 0x90
