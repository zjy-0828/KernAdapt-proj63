"""Four cold boots of the same combined ELF and PI kernel, varying only Nest."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
repo = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/'tests/proj63/phase4-search'))
from experiment import points, qemu_command, sha

p=argparse.ArgumentParser()
for key in ('out','lab','elf','kernel','manifest','gen'):
    p.add_argument('--'+key,type=Path,required=True)
a=p.parse_args()
out=a.out.resolve()
out.mkdir(parents=True,exist_ok=False)
for mode in ('off','on'):
    init=out/('init-'+mode)
    s=(repo/'tests/proj63/phase4-search/guest-init').read_text()
    s=s.replace('/bin/scx_lockcoop --mutex-pi', 'LOCKCOOP_MUTEX_SLOW_ONLY=1 /bin/scx_lockcoop --pi-gate-urgent '+('--nest-prefer-idle-prev ' if mode=='on' else '')+'--mutex-pi')
    init.write_text(s)
    listing=out/(mode+'.list')
    fields=[l.split() for l in a.manifest.read_text().splitlines()]
    for f in fields:
        if f[:2]==['file','/init']: f[2]=str(init)
        if f[:2]==['file','/bin/scx_lockcoop']: f[2]=str(a.elf.resolve())
    listing.write_text('\n'.join(' '.join(f) for f in fields)+'\n')
    with (out/(mode+'.cpio')).open('wb') as f:
        subprocess.run([a.gen,'-t','0',listing],stdout=f,check=True)
q,env,version=qemu_command(a.lab.resolve(),'tcg')
q[q.index('-smp')+1]='4,sockets=1,cores=4,threads=1'
q[q.index('-m')+1]='1536M'
for i,mode in enumerate(('off','on','on','off'),1):
    name=f'{i}-{mode}'
    rd=out/(mode+'.cpio')
    cmd=[*q,'-kernel',str(a.kernel),'-initrd',str(rd),'-append',f'console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr clocksource=hpet route.arm=both route.profile=futex route.id={name} route.knob=ref']
    serial=out/(name+'.txt')
    with serial.open('xb') as f:
        try: rc=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=150).returncode
        except subprocess.TimeoutExpired: rc='timeout'
    text=serial.read_text(errors='replace')
    data=dict(cmd=cmd,elf=sha(a.elf),initrd=sha(rd),kernel=sha(a.kernel),serial=sha(serial),rc=rc,mode=mode)
    try:
        if rc!=0 or f'ROUTE_DONE id={name} arm=both active=enabled final=disabled' not in text or 'reboot: Power down' not in text or 'MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1' not in text: raise ValueError('lifecycle/attachment')
        data['windows']=points(text)
    except (KeyError,IndexError,ValueError) as err: data['error']=str(err)
    (out/(name+'.json')).write_text(json.dumps(data,indent=2)+'\n')
    print(name,data.get('error','pass'),flush=True)
