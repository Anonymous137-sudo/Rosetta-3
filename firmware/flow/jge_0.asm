BITS 16
    mov ax,0
    sub ax,strict word 1
    jge short done
    mov bx,0x1357
    done: hlt
    times 16-($-$$) db 0x90
