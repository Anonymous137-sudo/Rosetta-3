BITS 16
    mov sp,0x1200
    ret
    times 16-($-$$) db 0x90
