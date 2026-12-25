BITS 16
    mov sp,0xfff2
    call done
    done: hlt
    times 16-($-$$) db 0x90
