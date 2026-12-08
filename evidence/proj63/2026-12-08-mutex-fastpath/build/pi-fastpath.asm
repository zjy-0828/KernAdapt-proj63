
build-pi/vmlinux:     file format elf64-x86-64


Disassembly of section .text:

ffffffff81681480 <mutex_lock>:
ffffffff81681480:	e8 3b c8 bb ff       	call   ffffffff8123dcc0 <__fentry__>
ffffffff81681485:	65 48 8b 15 8b 6b 97 	mov    %gs:0x976b8b(%rip),%rdx        # ffffffff81ff8018 <current_task>
ffffffff8168148c:	00 
ffffffff8168148d:	31 c0                	xor    %eax,%eax
ffffffff8168148f:	f0 48 0f b1 57 18    	lock cmpxchg %rdx,0x18(%rdi)
ffffffff81681495:	75 01                	jne    ffffffff81681498 <mutex_lock+0x18>
ffffffff81681497:	c3                   	ret    
ffffffff81681498:	eb d6                	jmp    ffffffff81681470 <proj63_mutex_lock_slowpath>

Disassembly of section .init.text:

Disassembly of section .altinstr_aux:

Disassembly of section .altinstr_replacement:

Disassembly of section .exit.text:
