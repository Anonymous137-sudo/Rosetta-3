BITS 16
    mov ax,12
    again: sub ax,strict word 1
    jnz short again
    hlt
    times 16-($-$$) db 0x90
