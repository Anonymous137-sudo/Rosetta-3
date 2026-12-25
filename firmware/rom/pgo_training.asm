; ROSETTA 3
; R3-010C
; Independent native compiler PGO training fixture.
;
; Uses only previously implemented guest instructions.
; This image is excluded from performance evaluation.

bits 16

    mov ax, 0x1357

    mov [0x0401], ax

    mov ax, [0x0401]

    xor ax, strict word 0x00FF

    hlt

    times 16 - ($ - $$) db 0x90
