"""Add three off-loop diagnostic sites to the H-only sampled trace.
Requires the exact x86_64 kernel build and its linked, unstripped vmlinux.
"""
from pathlib import Path
import hashlib,subprocess,sys
src,out,image,elf=map(Path,sys.argv[1:])
expected="7a1a5b6f0a04a92604d63508e5c8fb8a72532584c9dd00d9e651a969c351837c"
if hashlib.sha256(image.read_bytes()).hexdigest()!=expected or hashlib.sha256((elf.parent/"arch/x86/boot/bzImage").read_bytes()).hexdigest()!=expected:
    raise ValueError("incompatible kernel")
fn="rt_mutex_slowlock_block.constprop.0"
asm=subprocess.check_output(["objdump","-d","--disassemble="+fn,str(elf)],text=True)
sites={"spin_in":(0xec,"ffffffff8168f18c:","__rcu_read_lock"),"spin_sleep":(0x36,"ffffffff8168f0d6:","__rcu_read_unlock"),"spin_retry":(0x133,"ffffffff8168f1d3:","__rcu_read_unlock")}
anchor='    trace_event("syscalls/sys_enter_futex",filter);'
s=src.read_text()
assert s.count(anchor)==1
probes=[]
for name,(offset,address,symbol) in sites.items():
    if not any(address in line and symbol in line for line in asm.splitlines()):
        raise ValueError("unexpected instruction at "+address)
    probes += [f'    trace_setting("kprobe_events","p:proj63/{name} {fn}+0x{offset:x}\\n");',
               f'    trace_event("proj63/{name}",filter);']
out.write_text(s.replace(anchor,'\n'.join(probes)+'\n'+anchor))
