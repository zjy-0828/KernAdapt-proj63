"""Fixed-PI, fixed-scheduler ablations, with an independent cold guest per arm."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from statistics import median
from runpy import run_path
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'mutex-vm'))
from run import qemu_command,sha
unpack=run_path(str(here.parent/'route-stage4'/'audit.py'))['unpack_loader']
arms=['base','sensor','policy','trace','action']
plan=[(b+1,arm) for b in range(5) for arm in arms[b:]+arms[:b]]

def require(test,msg):
    if not test: raise ValueError(msg)

def dump(path, data):
    with path.open('x') as f: json.dump(data,f,indent=2)

def launch(args):
    out=args.out;out.mkdir(parents=True,exist_ok=False)
    q,env,ver=qemu_command(args.lab.resolve(),'tcg')
    q[q.index('-smp')+1]='4,sockets=1,cores=4,threads=1'
    q[q.index('-m')+1]='1536M'
    require(set(range(20,24))<=os.sched_getaffinity(0),'assigned host CPUs')
    m=dict(id=uuid.uuid4().hex,mask='20-23',plan=plan,kernel=sha(args.kernel),initrd=sha(args.initrd),qemu=ver)
    dump(out/'manifest.json',m)
    for block,arm in plan:
        stem=f'{block:02d}-{arm}';bid=m['id']+'-'+stem
        cmd=['taskset','-c',m['mask'],*q,'-kernel',str(args.kernel.resolve()),'-initrd',str(args.initrd.resolve()),
             '-append','console=ttyS0,115200 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet overhead.arm='+arm+' overhead.id='+bid]
        raw=out/(stem+'.serial.txt');print(stem,flush=True)
        with raw.open('xb') as f:
            try: rc=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=120).returncode
            except subprocess.TimeoutExpired: rc='timeout'
        dump(out/(stem+'.json'),dict(rc=rc,sha=sha(raw),cmd=cmd,arm=arm,id=bid))

def replay(out):
    m=json.loads((out/'manifest.json').read_text());require(m['plan']==[list(p) for p in plan] and m['mask']=='20-23','plan')
    rows=[];bad=[]
    for b,arm in plan:
        stem=f'{b:02d}-{arm}';raw=out/(stem+'.serial.txt');j=json.loads((out/(stem+'.json')).read_text())
        try:
            require(j['sha']==sha(raw) and j['rc']==0 and j['cmd'][0:3]==['taskset','-c','20-23'],'boot identity')
            text=unpack(raw.read_text());bid=m['id']+'-'+stem
            flags = {'base':'--sensor-only','policy':'','sensor':'--sensor-only --mutex-pi',
                     'action':'--mutex-pi','trace':'--mutex-pi-trace'}
            actions = 'off' if arm in ('base','sensor') else 'on'
            require(f'Sync path profile=futex user_probes=off actions={actions} switch=all' in text,
                    'runtime policy state')
            require(f'OH_BEGIN id={bid} arm={arm} options=[{flags[arm]}] state=enabled ops=lockcoop' in text and f'OH_END id={bid} state=enabled ops=lockcoop' in text and
                    f'OH_EXIT id={bid} state=disabled' in text and text.count('reboot: Power down')==1 and
                    'Kernel panic' not in text and 'EXIT: unregistered from user space' in text,'clean mounted interval')
            observe=arm in ('sensor','action','trace')
            ids=re.findall(r'^MUTEX_ORDINARY_LINK hook=(\w+) tracing=1 id=\d+ prog=\d+ btf=\d+$',text,re.M)
            require(ids==(['lock_enter','lock_exit','unlock_enter'] if observe else []),'actual public hook set')
            require(('MUTEX_PI_STATUS lost=0 map_failed=0' in text)==(arm=='trace'),'ring/trace switch')
            batches=[dict(x.split('=') for x in l.split()) for l in re.findall(r'\bP63SOLO (batch=[^\n]+)',text)]
            require([int(v['batch']) for v in batches]==list(range(6)) and all(v['ops']=='32768' and v['locked']=='0' and v['class']=='2' for v in batches),'solo batches/class')
            lock=batches[0]['lock']
            require(all(v['lock']==lock for v in batches), 'one private uncontended lock')
            require(not any(l.startswith('MUTEX_PI ns=') and f' lock={lock} ' in l
                            for l in text.splitlines()), 'unexpected PI event for solo lock')
            if arm in ('base','sensor'):
                counts=re.findall(r'path actions nest/short/strong/boost_denied=(\d+)/(\d+)/(\d+)/(\d+)',text)
                require(counts and all(all(int(v)==0 for v in row[:3]) for row in counts),'no policy actions')
            times=lambda k:median(int(v[k])/32768 for v in batches[1:])
            rows.append((b,arm,times('wall_ns'),times('cpu_ns')))
        except (ValueError,TypeError) as err: bad.append((stem,str(err)))
    for row in rows: print('%s,%s,%.6f,%.6f'%row)
    print('failures',bad,file=sys.stderr)
    require(not bad,'incomplete full fixed sample')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=('run','replay'));p.add_argument('out',type=Path)
    for k in ('kernel','initrd','lab'):p.add_argument('--'+k,type=Path)
    a=p.parse_args()
    if a.action=='run':launch(a)
    replay(a.out)
