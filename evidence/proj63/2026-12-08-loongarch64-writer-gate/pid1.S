.global _start
_start:
 li.w $a0, 1
 la.local $a1, msg
 li.w $a2, 24
 li.w $a7, 64
 syscall 0
 li.w $a0, 0xfee1dead
 li.w $a1, 0x28121969
 li.w $a2, 0x4321fedc
 li.w $a3, 0
 li.w $a7, 142
 syscall 0
1: b 1b
msg: .ascii "P63_LOONGARCH_USERSPACE\n"
