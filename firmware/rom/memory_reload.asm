bits 16

    mov ax, 0xBEEF
    mov [0x0301], ax
    mov ax, 0x0000
    mov ax, [0x0301]
    hlt

    times 16 - ($ - $$) db 0x90