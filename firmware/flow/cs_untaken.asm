BITS 16
    jz short $+12
    hlt
    times 16-($-$$) db 0x90
