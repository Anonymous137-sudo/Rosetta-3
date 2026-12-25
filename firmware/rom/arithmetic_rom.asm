bits 16

    mov ax, 0x7FFF
    add ax, strict word 0x0001
    add ax, strict word 0x8000
    sub ax, strict word 0x0001
    hlt

    times 16 - ($ - $$) db 0x90
