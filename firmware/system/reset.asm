bits 16
jmp 0:0x1000
times 16-($-$$) db 0x90
