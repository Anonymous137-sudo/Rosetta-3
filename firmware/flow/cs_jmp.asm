BITS 16
    jmp short $+12
    times 16-($-$$) db 0x90
