bits 16
org 0xFFF0

mov sp, 0x8000
mov ax, 12
mov cx, 0

div cx

hlt

times 16 - ($ - $$) db 0x90