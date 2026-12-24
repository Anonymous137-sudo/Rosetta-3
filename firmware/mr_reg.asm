bits 16

    mov sp, 0xA55A
    mov si, sp
    db 0x8B, 0xFE ; MOV DI, SI, forced reverse encoding
    hlt
    times 16 - ($ - $$) db 0x90
