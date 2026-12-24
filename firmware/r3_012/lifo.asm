BITS 16
    mov sp,0x400
    mov cx,0x1234
    mov bx,0xabcd
    push cx
    push bx
    pop si
    pop di
    hlt
    times 16-($-$$) db 0x90
