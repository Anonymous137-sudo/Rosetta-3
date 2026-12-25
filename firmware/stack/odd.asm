BITS 16
    mov sp,0x201
    pop bp
    push bp
    pop ax
    hlt
    times 16-($-$$) db 0x90
