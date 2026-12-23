.section .text
.global _start
_start:
    mov x0, #1
    adr x1, msg
    mov x2, #20
    mov x8, #64
    svc #0
    ldr w0, =0xfee1dead
    ldr w1, =0x28121969
    ldr w2, =0x4321fedc
    mov x3, #0
    mov x8, #142
    svc #0
1:  b 1b
msg: .ascii "P63_ARM64_USERSPACE\n"
