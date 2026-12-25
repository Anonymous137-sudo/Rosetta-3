BITS 16
    jmp short done
    times 3 db 0x90
    done: hlt
    times 16-($-$$) db 0x90
