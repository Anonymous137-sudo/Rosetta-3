BITS 16
    mov ax,5
    again: call worker
    sub ax,strict word 1
    jnz short again
    hlt
    worker: ret
    times 16-($-$$) db 0x90
