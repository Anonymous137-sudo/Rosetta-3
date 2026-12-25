BITS 16
    jmp short run
    worker: ret
    run: call worker
    hlt
    times 16-($-$$) db 0x90
