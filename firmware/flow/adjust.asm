BITS 16
    mov sp,0x303
    call worker
    hlt
    worker: ret 0xfffe
    times 16-($-$$) db 0x90
