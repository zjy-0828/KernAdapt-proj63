"""Exercise three enabled PI implementations and mixed chains under one scheduler."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
repo=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(repo/'tests/proj63/mutex-vm'))
from run import qemu_command, sha
p=argparse.ArgumentParser()
for key in ('out','lab','elf','kernel','manifest','gen'):
    p.add_argument('--'+key,type=Path,required=True)
p.add_argument('--policy',choices=('D','E'),default='E')
p.add_argument('--trace-drain',action='store_true')
a=p.parse_args()
d=a.out.resolve()
d.mkdir(parents=True,exist_ok=False)
init=d/'init'
s=(repo/'tests/proj63/route-stage4/guest-init').read_text()
extra='LOCKCOOP_MUTEX_SLOW_ONLY=1 ' if a.policy=='E' else ''
flags='--pi-gate-urgent --nest-prefer-idle-prev ' if a.policy=='E' else ''
s=s.replace('LOCKCOOP_REPORT_READY=1 /bin/scx_lockcoop',f'LOCKCOOP_REPORT_READY=1 {extra}/bin/scx_lockcoop {flags}--mutex-pi')
mark='for mod in proj63_typed_function proj63_typed_action;'
assert s.count(mark)==1
s=s.replace(mark,'for mod in proj63_route_probe proj63_mixed_fixture proj63_typed_function proj63_typed_action;')
if a.trace_drain:
    mark='for mod in proj63_route_probe'
    s=s.replace(mark,'''tr=/sys/kernel/tracing
 echo mono > "$tr/trace_clock"
 echo 0 > "$tr/tracing_on"
 echo 'prev_comm == "p63typed/drain" || next_comm == "p63typed/drain"' > "$tr/events/sched/sched_switch/filter"
 echo 1 > "$tr/events/sched/sched_switch/enable"
 echo > "$tr/trace"
 echo 1 > "$tr/tracing_on"
 '''+mark)
    s=s.replace('echo "STAGE4_AFTER','echo 0 > "$tr/tracing_on"\n $b cat "$tr/trace"\n echo "STAGE4_AFTER')
init.write_text(s)
fields=[l.split() for l in a.manifest.read_text().splitlines()]
for f in fields:
    if f[:2]==['file','/init']: f[2]=str(init)
    if f[:2]==['file','/bin/scx_lockcoop']: f[2]=str(a.elf.resolve())
listing=d/'root.list'
listing.write_text('\n'.join(' '.join(f) for f in fields)+'\n')
rd=d/'root.cpio'
with rd.open('wb') as f:subprocess.run([a.gen,'-t','0',listing],stdout=f,check=True)
q,env,version=qemu_command(a.lab.resolve(),'tcg')
q[q.index('-smp')+1]='6,sockets=1,cores=6,threads=1'
q[q.index('-m')+1]='1536M'
cmd=[*q,'-kernel',str(a.kernel),'-initrd',str(rd),'-append','console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr clocksource=hpet proj63.boot_id='+a.policy+' proj63.integration=both proj63.stage4_suite=functional']
serial=d/'serial.txt'
with serial.open('xb') as f:
    try: rc=subprocess.run(cmd,env=env,stdout=f,stderr=subprocess.STDOUT,timeout=180).returncode
    except subprocess.TimeoutExpired: rc='timeout'
(d/'boot.json').write_text(json.dumps(dict(cmd=cmd,policy=a.policy,elf=sha(a.elf),kernel=sha(a.kernel),cpio=sha(rd),serial=sha(serial),rc=rc),indent=2)+'\n')
