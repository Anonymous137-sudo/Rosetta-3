BITS 16
    mov sp,0xffff
    ret
    times 16-($-$$) db 0x90
