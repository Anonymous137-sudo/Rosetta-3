BITS 16
    call outer
    hlt
    outer: call inner
    ret
    inner: ret
    times 16-($-$$) db 0x90
