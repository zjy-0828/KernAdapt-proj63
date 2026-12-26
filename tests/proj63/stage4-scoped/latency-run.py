# SPDX-License-Identifier: MIT
"""Run the immutable six-boot native/Q/GROUP cohort, one guest at a time.

This is ordinary lock performance testing in owned disposable guests. WSL
logical vCPU pinning + an advisory host slot do not certify physical cores.
Never starts a build; never stops another owner's process.
"""
import argparse, fcntl, hashlib, importlib.util, json, os, re, shutil, socket, subprocess, tempfile, time
from datetime import datetime, timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
REPO=HERE.parents[2]
spec=importlib.util.spec_from_file_location('latency_check',HERE/'latency-check.py')
check=importlib.util.module_from_spec(spec);spec.loader.exec_module(check)
HEAVY=Path.home()/'.cache/kernadapt-proj63/host-heavy.lock'
QEMU_ROOT=Path(os.environ.get("QEMU_ROOT",Path.home()/"proj63-runtime/qemu"))


def need(ok,why):
    if not ok: raise RuntimeError(str(why))


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for b in iter(lambda:f.read(2**20),b''):h.update(b)
    return h.hexdigest()


def write(path,value):
    with Path(path).open('x') as f:json.dump(value,f,indent=2,sort_keys=True,allow_nan=False);f.write('\n')


def now():return datetime.now(timezone.utc).isoformat()
def host():return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def git(*args):
    return subprocess.check_output(['git','-C',str(REPO),*args],env=dict(os.environ,GIT_OPTIONAL_LOCKS='0'),text=True).strip()


def freeze(expected):
    need(re.fullmatch('[0-9a-f]{40}',expected) and git('rev-parse','HEAD')==expected,'frozen SHA drift')
    need(not git('status','--porcelain=v1'),'frozen checkout is not clean')


def manifest(root, name):
    subprocess.run(['sha256sum','--strict','--quiet','-c',str(name)],cwd=root,check=True)


def config(path):
    cfg={}
    for line in path.read_text().splitlines():
        m=re.fullmatch(r'(?:# )?CONFIG_(\w+)(?:=(.*)| is not set)',line)
        if m:cfg[m[1]]=m[2] or 'n'
    return cfg


def identity(run, arm, pinned):
    r=run/'receipt'
    need((r/'git-head').read_text().strip()==pinned,'receipt commit mismatch')
    need((r/'built').is_file() and (r/'profile').read_text().strip()=='release' and (r/'fixture').read_text().strip()=='latency','not a frozen release latency build')
    need((r/'arm').read_text().strip()=={'N':'native','Q':'reference','G':'group'}[arm],'independent arm mismatch')
    manifest(REPO,r/'repo-inputs.sha256');manifest(run,r/'build.sha256');manifest(run/'linux',r/'source.sha256')
    cfg=config(r/'final.config')
    need((r/'final.config').read_bytes()==(r/'embedded.config').read_bytes(),'embedded config mismatch')
    need((run/'linux/kernel/review.c').read_bytes()==(r/'fixture.c').read_bytes(),'fixture bytes changed')
    need(cfg.get('BUG')=='y' and cfg.get('SMP')=='y' and cfg.get('HIGH_RES_TIMERS')=='y' and cfg.get('PREEMPT_RT','n')=='n','release base settings')
    need(all(cfg.get(k,'n')=='n' for k in ('KASAN','KCSAN','PROVE_LOCKING','DEBUG_ATOMIC_SLEEP','PROJ63_SPIN_PI','PROJ63_GROUP_UDF','PROJ63_GROUP_ADAPTIVE_WAIT','PROJ63_GROUP_SHORT_WAIT')),'mixed debug or excluded feature')
    legacy=('PROJ63_MUTEX_PI','PROJ63_RWSEM_PI','PROJ63_RWSEM_READER_PI','PROJ63_RWLOCK_PI','PROJ63_RWLOCK_READER_PI')
    if arm=='N':need(not any(k.startswith('PROJ63_') for k in cfg),'not pristine native')
    else:need(all(cfg.get(k)=='y' for k in legacy),'Q configuration mismatch')
    need(all((cfg.get(k,'n')=='y')==(arm=='G') for k in ('PROJ63_GROUP_PI','PROJ63_SOURCE_PI')),'group/source setting mismatch')
    # Compare all non-project effective settings exactly across the cohort.
    relevant={k:v for k,v in cfg.items() if not k.startswith('PROJ63_')}
    return dict(arm=arm,git=pinned,dir=str(run),image=sha(run/'bzImage'),fixture=sha(r/'fixture.c'),config=sha(r/'final.config'),receipt=sha(r/'build.sha256'),repo_inputs=sha(r/'repo-inputs.sha256'),seed=sha(r/'seed.config'),comparable_config=hashlib.sha256(json.dumps(relevant,sort_keys=True).encode()).hexdigest())


def guard(bootid, own=None):
    need(host()==bootid,'WSL boot identity changed')
    need(shutil.disk_usage(REPO).free>=25*2**30,'workspace free below 25GiB')
    rows=subprocess.check_output(['ps','-eo','pid=,comm='],text=True)
    bad=[]
    for l in rows.splitlines():
        pid,name=l.split(None,1)
        if int(pid)!=own and (name.startswith('qemu-system-') or re.fullmatch(r'(?:qemu-kvm|make|gmake|ninja|cc1(?:plus)?|gcc|g\+\+|clang(?:\+\+)?|ld|ld\.lld|lld)(?:-\d+)?',name)):bad.append((pid,name))
    need(not bad,('unexpected build/VM activity',bad))


class QMP:
    def __init__(self,p,path,trace):
        self.s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.s.settimeout(3);self.trace=trace;self.i=0
        end=time.monotonic()+10
        while True:
            need(p.poll() is None and time.monotonic()<end,'QMP unavailable')
            try:self.s.connect(str(path));break
            except (ConnectionRefusedError,FileNotFoundError):time.sleep(.05)
        self.f=self.s.makefile('rb');need('QMP' in self.read(),'QMP greeting');self.cmd('qmp_capabilities')
    def log(self,msg):self.trace.write(json.dumps(msg,sort_keys=True)+'\n');self.trace.flush()
    def read(self):
        raw=self.f.readline();need(raw,'QMP EOF');msg=json.loads(raw);self.log(msg);return msg
    def cmd(self,name):
        self.i+=1;msg=dict(execute=name,id=self.i);self.log(msg);self.s.sendall((json.dumps(msg)+'\r\n').encode())
        while True:
            msg=self.read()
            if 'event' in msg:continue
            need(msg.get('id')==self.i and 'return' in msg,('QMP response',msg));return msg['return']
    def close(self):self.f.close();self.s.close()


def tids(pid):return {int(x.name) for x in Path(f'/proc/{pid}/task').iterdir()}
def affinity(pid,pins,ctl):
    actual=tids(pid);need(set(pins)<=actual,'lost vCPU thread')
    for t in actual:need(os.sched_getaffinity(t)=={pins.get(t,ctl)},('QEMU affinity changed',t))


def initrd(out,run):
    busy=Path(shutil.which('busybox') or '/unavailable');need(busy.is_file(),'busybox absent')
    need('statically linked' in subprocess.check_output(['file',str(busy)],text=True),'busybox must be static')
    init=out/'guest-init';init.write_text('#!/bin/sh\necho GUEST_DONE\n/bin/busybox reboot -f\n')
    desc=out/'cpio.list';desc.write_text(f'dir /bin 0755 0 0\nfile /bin/busybox {busy} 0755 0 0\nslink /bin/sh busybox 0777 0 0\nfile /init {init} 0755 0 0\n')
    ram=out/'ram.cpio'
    with ram.open('xb') as f:subprocess.run([str(run/'obj/usr/gen_init_cpio'),str(desc)],stdout=f,check=True)
    return ram


def run_boot(args, out, run, arm, number, evidence, platform, ram, bootid):
    rest=args.deadline-time.time();need(rest>=60,'deadline insufficient for another cold boot')
    m=dict(arm=arm,index=number,identity=evidence,platform=platform,boot_id=bootid,start_utc=now(),start_ns=time.monotonic_ns(),guard_samples=0,ok=False,rc=None,error=None,reaped=False)
    serial=out/f'{number:02}-{arm}.log';trace=serial.with_suffix('.qmp.jsonl');receipt=serial.with_suffix('.json')
    p=None;q=None
    try:
        freeze(args.freeze);guard(bootid)
        need(identity(run,arm,args.freeze)==evidence,'image/receipt drift before boot')
        with tempfile.TemporaryDirectory(prefix='p63-qmp-') as tmp, serial.open('xb') as log, trace.open('x') as tr:
            sock=Path(tmp)/'qmp.sock';exe=QEMU_ROOT/'usr/bin/qemu-system-x86_64';bios=QEMU_ROOT/'usr/share/seabios/bios-256k.bin'
            cmd=['taskset','-c',','.join(map(str,args.cpus+[args.control])),str(exe),'-L',str(QEMU_ROOT/'usr/share/qemu'),'-bios',str(bios),'-nodefaults','-display','none','-serial','stdio','-nic','none','-no-reboot','-accel','kvm','-cpu','host','-m','1024','-smp','6','-initrd',str(ram),'-kernel',str(run/'bzImage'),'-S','-qmp',f'unix:{sock},server=on,wait=off','-append','console=ttyS0 panic=1 nokaslr printk.time=0 loglevel=7 '+check.ARGS]
            m['cmd']=cmd
            env=dict(os.environ,LD_LIBRARY_PATH=str(QEMU_ROOT/'usr/lib/x86_64-linux-gnu')+':'+str(QEMU_ROOT/'lib/x86_64-linux-gnu'))
            try:
                p=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=env)
                q=QMP(p,sock,tr);need(q.cmd('query-status')['running'] is False and q.cmd('query-kvm')['enabled'] is True,'KVM/paused witness missing')
                rows=q.cmd('query-cpus-fast');need(sorted(x['cpu-index'] for x in rows)==list(range(6)),'six distinct guest CPUs required')
                pins={int(x['thread-id']):args.cpus[x['cpu-index']] for x in rows};need(len(pins)==6 and p.pid not in pins and set(pins)<=tids(p.pid),'unexpected vCPU IDs')
                for t in tids(p.pid):os.sched_setaffinity(t,{pins.get(t,args.control)})
                affinity(p.pid,pins,args.control);m['vcpus']=pins;m['control_cpu']=args.control
                guard(bootid,p.pid);q.cmd('cont')
                deadline=time.monotonic()+min(args.timeout,rest)
                while p.poll() is None:
                    try:p.wait(timeout=min(1,max(.01,deadline-time.monotonic())))
                    except subprocess.TimeoutExpired:
                        if p.poll() is not None:break
                        need(time.monotonic()<deadline and time.time()<args.deadline,'VM timeout/deadline')
                        guard(bootid,p.pid);m['guard_samples']+=1
                        try:affinity(p.pid,pins,args.control)
                        except (FileNotFoundError,ProcessLookupError):
                            if p.poll() is None:raise
                m['rc']=p.wait();m['reaped']=True;need(m['rc']==0 and m['guard_samples']>0,('guest exit/guard',m['rc']))
            finally:
                if q:q.close()
                if p:
                    if p.poll() is None:
                        p.terminate()
                        try:p.wait(5)
                        except subprocess.TimeoutExpired:p.kill();p.wait()
                    m['rc']=p.wait();m['reaped']=True
        guard(bootid);freeze(args.freeze);need(identity(run,arm,args.freeze)==evidence,'image/receipt drift after boot')
        need(platform==platform_ids(ram),'platform drift')
        m['metrics']=check.inspect(arm,serial);need(m['metrics']['structural'],'invalid serial structure')
        m['ok']=True
    except (Exception,KeyboardInterrupt) as err:m['error']=f'{type(err).__name__}: {err}'
    finally:
        m.update(end_ns=time.monotonic_ns(),end_utc=now(),end_boot_id=host(),serial_sha256=sha(serial) if serial.is_file() else None,qmp_sha256=sha(trace) if trace.is_file() else None)
        write(receipt,m)
    return m


def platform_ids(ram):
    return {name:sha(path) for name,path in [('qemu',QEMU_ROOT/'usr/bin/qemu-system-x86_64'),('bios',QEMU_ROOT/'usr/share/seabios/bios-256k.bin'),('initrd',ram)]}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--freeze',required=True);p.add_argument('--native',type=Path,required=True);p.add_argument('--q',type=Path,required=True);p.add_argument('--group',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--cpus',type=lambda x:list(map(int,x.split(','))),required=True);p.add_argument('--control',type=int,required=True);p.add_argument('--deadline-utc',required=True);p.add_argument('--timeout',type=int,default=450)
    a=p.parse_args();a.deadline=datetime.fromisoformat(a.deadline_utc.replace('Z','+00:00')).timestamp()
    need(len(set(a.cpus))==len(a.cpus)==6 and a.control not in a.cpus and set(a.cpus+[a.control])<=os.sched_getaffinity(0),'six permitted logical CPUs and separate permitted control CPU')
    freeze(a.freeze);bootid=host();runs={k:v.resolve(strict=True) for k,v in zip(('N','Q','G'),(a.native,a.q,a.group))}
    out=a.out.resolve();need(REPO not in (out,*out.parents),'run receipts outside frozen checkout');need(len(set(runs.values()))==3,'three separate run directories')
    HEAVY.parent.mkdir(parents=True,exist_ok=True)
    try:inherited=os.path.samestat(os.fstat(9),HEAVY.stat())
    except OSError:inherited=False
    fd=9 if inherited else os.open(HEAVY,os.O_CREAT|os.O_RDWR,0o600)
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
    affinity_before=os.sched_getaffinity(0)
    try:
        guard(bootid);os.sched_setaffinity(0,{a.control})
        ids={k:identity(run,k,a.freeze) for k,run in runs.items()}
        need(len({v['image'] for v in ids.values()})==3,'separate kernel image bytes')
        for key in ('fixture','seed','comparable_config'):need(len({v[key] for v in ids.values()})==1,('unmatched build input',key))
        out.mkdir(parents=True,exist_ok=False);ram=initrd(out,runs['N']);platform=platform_ids(ram)
        write(out/'plan.json',dict(freeze=a.freeze,order=check.ARMS,params=check.ARGS,identities=ids,platform=platform,boot_id=bootid,cpus=a.cpus,control=a.control,deadline=a.deadline_utc,start_utc=now(),logical_wsl_only=True))
        (out/'host.txt').write_text(subprocess.check_output(['lscpu'],text=True))
        paths=[];receipts=[]
        for i,k in enumerate(check.ARMS,1):
            if time.time()+60>=a.deadline:break
            m=run_boot(a,out,runs[k],k,i,ids[k],platform,ram,bootid);receipts.append(m)
            print(i,k,'structural',m['ok'],'gate',m.get('metrics',{}).get('status'),'error',m['error'],flush=True)
            if not m['ok']:break
            paths.append(out/f'{i:02}-{k}.log')
        result=check.cohort(paths) if len(paths)==6 else dict(status='HOLD',reason='incomplete fixed cohort',completed=len(paths),attempted=len(receipts))
        result['receipts']=[dict(index=r['index'],arm=r['arm'],ok=r['ok'],serial_sha256=r['serial_sha256'],qmp_sha256=r['qmp_sha256']) for r in receipts]
        write(out/'result.json',result)
        print('COHORT',result['status'],len(paths),flush=True)
        return 0 if result['status']=='PASS' else 1
    finally:
        os.sched_setaffinity(0,affinity_before)
        if not inherited:os.close(fd)


if __name__=='__main__':raise SystemExit(main())
