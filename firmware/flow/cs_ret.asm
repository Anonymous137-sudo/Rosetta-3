BITS 16
    mov ax,0xffff
    push ax
    ret
    times 16-($-$$) db 0x90
