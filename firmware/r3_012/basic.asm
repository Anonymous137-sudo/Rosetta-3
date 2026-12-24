BITS 16
    mov sp,0x303
    mov ax,0xbeef
    push ax
    pop dx
    hlt
    times 16-($-$$) db 0x90
