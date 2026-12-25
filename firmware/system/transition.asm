bits 16
org 0x1000
%ifndef CASE
%define CASE 0
%endif
%macro word_at 2
    mov ax,%2
    mov [%1],ax
%endmacro
; RAM is initially zero except for this program and the table pointers.
; Construct descriptor entries with guest instructions, including A=0.
mov sp,0x8000
word_at 0x608,0xffff
%if CASE=29
    word_at 0x60a,0x1000
%endif
%if CASE=1
    word_at 0x60c,0x9a00
    word_at 0x60e,0xcf
%elif CASE=2
    word_at 0x60c,0x1a00
%elif CASE=3
    word_at 0x60c,0xfa00
%elif CASE=4
    word_at 0x60c,0x9200
%elif CASE=5
    word_at 0x608,0x000f
    word_at 0x60c,0x9a00
%elif CASE=26
    word_at 0x60c,0x8200
%else
    word_at 0x60c,0x9a00
%endif
word_at 0x610,0xff
%if CASE=6
    word_at 0x614,0x9002
%elif CASE=7
    word_at 0x614,0x1202
%elif CASE=27
    word_at 0x614,0x9602
%else
    word_at 0x614,0x9202
%endif
word_at 0x618,0xffff
%if CASE=8
    word_at 0x61c,0x1203
%else
    word_at 0x61c,0x9203
%endif
mov eax,0x12345000
mov cr3,eax
mov edx,cr3
mov cr2,edx
mov ecx,cr2
mov eax,cr4
mov cr4,eax
lgdt [gdtr]
sgdt [0x700]
o32 lidt [idtr]
o32 sidt [0x706]
smsw [0x70c]
lmsw [0x70c]
mov eax,cr0
%if CASE=9
    mov eax,0xe0000011
%else
    or ax,strict word 1
%endif
mov cr0,eax
%if CASE=29
    jmp 8:(protected-0x1000)
%elif CASE=10
    jmp 0:protected
%elif CASE=11
    jmp 0xc:protected
%elif CASE=12
    jmp 0xb:protected
%elif CASE=1
    jmp dword 8:protected
%else
    jmp 8:protected
%endif
protected:
%if CASE=1
    bits 32
    mov eax,0x10
    mov ds,ax
    mov eax,0x18
    mov ss,ax
    mov esp,0x8000
    mov eax,0x11223344
    mov [0x20],eax
    mov eax,[0x20]
    add eax,strict dword 1
    call 8:service
    hlt
service:
    add eax,strict dword 2
    retf
    bits 16
%else
    mov ax,0x10
    mov ds,ax
    mov es,ax
    mov fs,ax
    mov gs,ax
%if CASE=13
    mov ax,0
%elif CASE=14
    mov ax,0x1b
%else
    mov ax,0x18
%endif
    mov ss,ax
    mov sp,0x8000
    mov bx,ss
    mov [0x30],ds
    mov es,[0x30]
    mov ax,0
    lmsw ax
    smsw si
%if CASE=29
    mov ax,0x4321
    hlt
%elif CASE=30
    mov eax,0x20
    mov cr4,eax
%elif CASE=31
    mov eax,1
    mov cr3,eax
%elif CASE=32
    mov eax,0x60000000
    mov cr0,eax
%elif CASE=33
    mov ax,0x13
    mov fs,ax
%elif CASE=34
    mov ax,0x1234
    mov [0xfe],ax
    mov ax,[0xfe]
    hlt
%elif CASE=35
    mov eax,0x60000011
    db 0x0f,0x22,0x00
    hlt
%elif CASE=15
    mov ds,ax
    mov ax,[0x20]
%elif CASE=16
    mov ax,[0xff]
%elif CASE=17
    db 0x8e,0xc8
%elif CASE=18
    ud2
%elif CASE=19
    mov eax,0x60000010
    mov cr0,eax
    jmp 0:real_again
real_again:
    hlt
%elif CASE=20
    db 0x0f,0x20,0xc8
%elif CASE=21
    db 0x0f,0x01,0xd0
%elif CASE=22
    db 0x67,0x8e,0x00
%elif CASE=23
    mov ax,0
    mov fs,ax
    hlt
%elif CASE=24
    mov ax,0x10
    mov ss,ax
    mov sp,0x102
    call 8:protected
    hlt
%elif CASE=28
    db 0x67,0xa1,0x20,0,0,0
    hlt
%else
    mov ax,0x1234
    mov [0x20],ax
    mov ax,[0x20]
    call 8:service
    hlt
service:
    add ax,strict word 2
    retf
%endif
%endif
gdtr:
%if CASE=25
    dw 14
%else
    dw 31
%endif
    dd 0xaa000600
idtr:
    dw 0x03ff
    dd 0xbb000800
