bits 16

lower_bank:
   mov ax, 0xA100
   mov cx, 0xA101
   mov dx, 0xA102
   mov bx, 0xA103
   hlt
   times 16 - ($ - lower_bank) db 0x90
upper_bank:
   mov sp, 0xA104
   mov bp, 0xA105
   mov si, 0xA106
   mov di, 0xA107
   hlt
   times 16 - ($ - upper_bank) db 0x90
   
   
   
