BITS 16
    mov sp,0x480
    mov bp,0xa105
    push bp
    mov bp,0x2222
    pop bp
    hlt
    times 16-($-$$) db 0x90
