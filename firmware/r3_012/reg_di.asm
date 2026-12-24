BITS 16
    mov sp,0x480
    mov di,0xa107
    push di
    mov di,0x2222
    pop di
    hlt
    times 16-($-$$) db 0x90
