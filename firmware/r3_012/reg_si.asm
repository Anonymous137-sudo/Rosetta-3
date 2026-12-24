BITS 16
    mov sp,0x480
    mov si,0xa106
    push si
    mov si,0x2222
    pop si
    hlt
    times 16-($-$$) db 0x90
