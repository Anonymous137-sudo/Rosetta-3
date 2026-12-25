BITS 16
    mov ax,2
    sub ax,strict word 1
    jle short done
    mov bx,0x1357
    done: hlt
    times 16-($-$$) db 0x90
