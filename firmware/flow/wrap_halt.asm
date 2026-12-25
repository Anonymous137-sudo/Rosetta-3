BITS 16
    jmp short last
    times 13 db 0x90
    last: hlt
    times 16-($-$$) db 0x90
