BITS 16
    jmp short site
    worker: ret
    times 10 db 0x90
    site: call worker
    times 16-($-$$) db 0x90
