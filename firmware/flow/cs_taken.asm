BITS 16
    jnz short $+12
    times 16-($-$$) db 0x90
