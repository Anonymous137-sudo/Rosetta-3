BITS 16
    mov si,0xf01d
    push si
    pop di
    hlt
    times 16-($-$$) db 0x90
