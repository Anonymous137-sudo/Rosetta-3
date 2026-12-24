BITS 16
    mov sp,0xfff0
    pop ax
    hlt
    times 16-($-$$) db 0x90
