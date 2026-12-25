BITS 16
    jmp short next
    next: jmp near done
    done: hlt
    times 16-($-$$) db 0x90
