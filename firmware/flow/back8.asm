BITS 16
    jmp short run
    done: hlt
    run: jmp short done
    times 16-($-$$) db 0x90
