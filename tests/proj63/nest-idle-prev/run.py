"""Build an isolated diagnostic ELF and run four ordered cold boots."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys

p = argparse.ArgumentParser()
for key in ('out','lab','tools','gen','kernel','manifest'):
    p.add_argument('--'+key, required=True, type=Path)
a = p.parse_args()
repo = Path(__file__).resolve().parents[3]
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)
source = Path('src/lockcoop/src/sched_ext')
shutil.copytree(repo/source, out/source)
bpf = out/source/'scx_lockcoop.bpf.c'
base = repo/'tests/proj63/nest-placement'
subprocess.run([sys.executable, base/'overlay.py', bpf], check=True)
s = bpf.read_text()
mark = 'diag_record_fallback(p, copy.anchor_cpu, cpu, DIAG_FALLBACK_IDLE_PREV);'
assert s.count(mark) == 1
s = s.replace(mark, '''if (copy.key.kind == LOCK_KEY_PRIVATE_FUTEX && p->comm[0] == 'P' && p->comm[1] == '6')
                bpf_printk("NEST tid=%u addr=%llx scope=%llx anchor=%d selected=%d reason=%d",
                           tid, copy.key.addr, copy.key.scope_id, copy.anchor_cpu, cpu, DIAG_FALLBACK_IDLE_PREV);
            ''' + mark)
bpf.write_text(s)
subprocess.run(['bash',repo/'tests/proj63/route-stage1/build-tool.sh',out,a.tools,out/'tool'],check=True)
# Start each request on CPU2, then widen the mask before sleeping.
s = (base/'placement.c').read_text()
mark = 'mask(fallback ? 3 : 1, 2);'
assert s.count(mark) == 1
(out/'fixture.c').write_text(s.replace(mark, 'mask(2, 2);\n\t\t'+mark))
subprocess.run(['gcc','-O2','-pthread',out/'fixture.c','-o',out/'fixture'],check=True)
for profile in ('off','on'):
    init = out/('init-'+profile)
    s = (base/'guest-init').read_text()
    if profile == 'on':
        s = s.replace('/bin/scx_lockcoop $opt', '/bin/scx_lockcoop --nest-prefer-idle-prev $opt')
    init.write_text(s)
    files = {'/init':init, '/bin/placement':out/'fixture','/bin/scx_lockcoop':out/'tool/scx_lockcoop'}
    manifest = []
    for line in a.manifest.read_text().splitlines():
        fields = line.split()
        if fields[0] == 'file' and fields[1] in files:
            fields[2] = str(files[fields[1]])
        manifest.append(' '.join(fields))
    listing = out/(profile+'.list')
    listing.write_text('\n'.join(manifest)+'\n')
    with (out/(profile+'.cpio')).open('wb') as f:
        subprocess.run([a.gen,listing],stdout=f,check=True)
for i,profile in enumerate(('off','on','on','off'),1):
    subprocess.run([sys.executable,repo/'tests/proj63/route-stage1/boot.py','--qemu-tools',
        repo/'tests/proj63/mutex-vm','--qemu-lab',a.lab,'--kernel',a.kernel,'--initrd',
        out/(profile+'.cpio'),'--mode','off','--out',out/(str(i)+'-'+profile)],check=True)
