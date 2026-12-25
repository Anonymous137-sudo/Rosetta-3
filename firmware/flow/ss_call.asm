BITS 16
    mov sp,1
    call done
    done: hlt
    times 16-($-$$) db 0x90
