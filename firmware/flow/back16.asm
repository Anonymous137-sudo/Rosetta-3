BITS 16
    jmp near run
    done: hlt
    run: jmp near done
    times 16-($-$$) db 0x90
