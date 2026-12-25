BITS 16
    jmp short last
    times 7 db 0x90
    last: db 0xe9
    times 16-($-$$) db 0x90
