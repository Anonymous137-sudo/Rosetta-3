bits 16
org 0xFFF0

mov sp, 0x8000

cli
sti
hlt

mov bx, 0xCAFE

hlt

times 16 - ($ - $$) db 0x90