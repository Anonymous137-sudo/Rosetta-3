bits 16

    or   ax, strict word 0x8001
    and  ax, strict word 0x00FF
    xor  ax, strict word 0x0002
    test ax, 0x8000
    hlt

    times 16 - ($ - $$) db 0x90