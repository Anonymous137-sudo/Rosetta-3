; Assemble one reset image per scenario with -D<scenario>.
bits 16
org 0xfff0
mov sp, 0x8000
%ifdef breakpoint
    int3
%elifdef overflow_clear
    into
%elifdef overflow_set
    mov ax, 0x7fff
    add ax, strict word 1
    into
%elifdef invalid
    ud2
%elifdef unsigned_overflow
    mov dx, 1
    mov cx, 1
    div cx
%elifdef signed_overflow
    mov dx, 0xffff
    mov ax, 0x8000
    mov cx, 0xffff
    idiv cx
%elifdef masked
    cli
    hlt
    mov bx, 0xcafe
%elifdef transfer
    mov ax, 0x1234
    mov [0x0301], ax
    mov ax, [0x0301]
%else
    %error Missing scenario
%endif
hlt
times 16-($-$$) db 0x90
