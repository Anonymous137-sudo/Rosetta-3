BITS 16
    jmp short $+16
    times 16-($-$$) db 0x90
