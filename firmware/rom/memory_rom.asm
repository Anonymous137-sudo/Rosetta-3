bits 16

    mov ax, [0x0201]
    add ax, strict word 0x0001
    mov [0x0203], ax
    mov ax, [0x0201]
    hlt

    times 16 - ($ - $$) db 0x90