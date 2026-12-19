#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent offline replay of the original 42 UDF KVM runs. Codex-assisted.
No VM, compiler, application modules or recorded Python programs are executed.
Run with python3 -IB replay42.py. Print JSON, leave all historical inputs alone.
"""
from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import json
import re

D = Path(__file__).resolve().parent
S = D.parent
Q = Path.home() / 'proj63-runtime/qemu/usr'
MEDIA = S / 'results/stage3.udf'
QEMU, BIOS = Q / 'bin/qemu-system-x86_64', Q / 'share/seabios/bios-256k.bin'
PINS = {
    'images.json': '9e7697f473ec31beb242a58aa8c84a779af123e09ae33dd3059fb94d235174e7',
    'smoke03/batch.json': '4773c23213fd7c2126aaa3356d63ae98fb34020fe0bfd2a4aa6bee237b9333b0',
    'paired03/batch.json': 'bc751f42250050acea4f42cc30a91f0011767deea72160211cc0bcf7c2fc51af',
    '../logs/udfbuild01.log': '4cfdddeab5326851477a3446ce70302b6afe44eaa98d2403773eff42aec32d34',
    '../logs/udf03.log': '07460be649107788df23452bb2405b67e797c1a2f6f59d6a2e991eb25a560a4c',
}
ARM = {'reader':'111', 'spin':'100', 'native':'011', 'writer':'110'}
BAD = re.compile(r'WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|FAIL|scheduling while atomic|'
                 r'possible circular locking|bad unlock balance|inconsistent lock state|'
                 r'INFO: task .* blocked|sleeping function called from invalid context|'
                 r'watchdog:.*lockup|turning off the locking correctness validator|rcu:.*stall|'
                 r'KA12_(BAD|CTL_ERROR)|UDF-fs: (?:error|warning)', re.I)
FLOW = ('BOOT STAT PAIR STAT PAIR REJECT PAIR STAT '
        'START USER LOOK ACT ACT EDGE END STAT '
        'START USER LOOK LOOK ACT ACT ACT EDGE EDGE END PAIR STAT '
        'START USER ACT ACT EDGE END PAIR STAT START USER ACT ACT EDGE END PAIR STAT '
        'BURST STAT STAT PAIR STAT PASS DONE').split()
A, B = ('111,222,644','111,222,755'), ('333,444,640','333,444,750')
BASE = (89, 79, 19)
FILES = ('identity.json','result.json','schedstat.before.json','schedstat.after.json',
         'qmp.jsonl','serial.log','stderr.log','verified.json')


def ck(ok, label):
    if not ok:
        raise ValueError(label)


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text())


def nums(s):
    return tuple(map(int, s.split(',')))


def cpio(folder):
    raw = bytearray((folder/'init.cpio').read_bytes())
    off, stamps = 0, []
    for expected in ('dev', 'dev/console', 'init', 'TRAILER!!!'):
        ck(raw[off:off+6] == b'070701', 'newc')
        fields = [int(raw[i:i+8],16) for i in range(off+6,off+110,8)]
        if expected != 'TRAILER!!!':
            stamps.append(fields[5])
            raw[off+46:off+54] = b'00000000'
        n, size = fields[11], fields[6]
        ck(fields[2:4] == [0,0] and raw[off+110:off+110+n] == expected.encode()+b'\0', 'cpio name')
        off = (off+110+n+3) & ~3
        if expected == 'dev/console':
            ck(fields[1] == 0o20600 and fields[9:11] == [5,1], 'console device')
        if expected == 'init':
            ck(fields[1] == 0o100755 and raw[off:off+size] == (folder/'init').read_bytes(), 'embedded PID 1')
        else:
            ck(size == 0, 'unexpected cpio payload')
        off = (off+size+3) & ~3
    ck(not any(raw[off:]) and len(set(stamps)) == 1, 'end of cpio')
    return dict(sha256=digest(folder/'init.cpio'), normalized=sha256(raw).hexdigest(),
                mtime=stamps[0], pid1=digest(folder/'init'))


def image(arm, pin):
    b = S / ('u01-'+arm)
    for key,name in [('kernel','bzImage'),('config','.config'),('map','System.map')]:
        ck(digest(b/name) == pin[key], 'build '+name)
    ck((b/'checkout').read_text().strip() == pin['checkout'], 'checkout')
    for line in (b/'files.sha256').read_text().splitlines():
        h, name = line.split()
        ck(h == digest(b/name), name)
    cfg = (b/'.config').read_text().splitlines()
    common = ('X86_64 SMP MULTIUSER BLOCK UDF_FS VIRTIO_PCI VIRTIO_BLK DEBUG_ATOMIC_SLEEP '
              'DEBUG_LOCK_ALLOC PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI')
    ck(all('CONFIG_'+x+'=y' in cfg for x in common.split()) and 'CONFIG_PREEMPT_RT=y' not in cfg and '# CONFIG_NET is not set' in cfg, 'debug config')
    flags = ('UDF_CRED_RWLOCK','RWLOCK_PI','RWLOCK_READER_PI')
    ck(''.join(str(int('CONFIG_PROJ63_'+x+'=y' in cfg)) for x in flags) == ARM[arm], 'arm')
    return digest(b/'boot-id')


def identity(x, folder, arm, key, pin, batch, boot):
    b = S / ('u01-'+arm)
    start = x['identity.json']
    result = x['result.json']
    rd = folder/'init.cpio'
    args = 'console=ttyS0,115200 loglevel=7 panic=-1 nokaslr printk.devkmsg=on udf.ka_diag=1 ka_udf_id='+key
    cmd = [str(QEMU),'-machine','pc,accel=kvm','-cpu','host','-S','-smp','4','-m','768M',
           '-nodefaults','-no-reboot','-display','none','-nic','none','-L',str(Q/'share/qemu'),
           '-bios',str(BIOS),'-qmp','stdio','-serial','file:serial.log',
           '-drive',f'if=none,id=udfdisk,file={MEDIA},readonly=on,format=raw',
           '-device','virtio-blk-pci,drive=udfdisk','-kernel',str(b/'bzImage'),
           '-initrd',str(rd),'-append',args]
    expected = dict(cmd=cmd, start=start['start'], boot=boot, kernel=pin['kernel'],
                    cpus=4, timeout=90, ok=False, required=['KA_UDF_PASS id='+key,'KA_GUEST_DONE'])
    for name, path in [('media',MEDIA),('initrd',rd),('qemu',QEMU),('bios',BIOS)]:
        expected[name] = batch['inputs'][str(path)]
    ck(start == expected and start['start'] >= int(batch['stamp']), 'identity')
    ck(result == dict(expected,ok=True,exit=0,end=result['end']) and not x['stderr.log'], 'QEMU result')
    return args


def qmp(x):
    q = iter(x['qmp.jsonl'])
    ck(next(q)['QMP']['version']['qemu'] == {'major':6,'minor':2,'micro':0}, 'QEMU greeting')
    commands = ('qmp_capabilities','query-status','query-kvm','query-block','query-cpus-fast','cont','quit')
    replies = {}
    events = []
    for i, op in enumerate(commands, 1):
        ck(next(q,None) == dict(id=i,execute=op,arguments={}), 'request '+op)
        if i >= 6:
            event = next(q)
            ck(event['event'] == ('RESUME' if i==6 else 'SHUTDOWN'), 'QMP event')
            if i == 7:
                ck(event['data'] == dict(guest=False,reason='host-qmp-quit'), 'QMP shutdown')
            stamp = event['timestamp']
            events.append(stamp['seconds']*10**9+stamp['microseconds']*1000)
        reply = next(q)
        ck(set(reply)=={'id','return'} and reply['id']==i, 'reply '+op)
        replies[op] = reply['return']
    ck(not list(q) and all(replies[k] == {} for k in ('qmp_capabilities','cont','quit')), 'QMP trailer')
    ck(replies['query-status']==dict(status='prelaunch',running=False,singlestep=False)
       and replies['query-kvm']==dict(enabled=True,present=True), 'KVM')
    blk, = replies['query-block']
    ins = blk['inserted']
    img = ins['image']
    ck(blk['device']=='udfdisk' and blk['io-status']=='ok' and ins['ro'] is True and
       ins['file']==img['filename']==str(MEDIA) and ins['drv']==img['format']=='raw' and
       not img['dirty-flag'] and img['virtual-size']==MEDIA.stat().st_size, 'read-only media')
    cpus = replies['query-cpus-fast']
    ck(len(cpus)==4 and sorted(c['cpu-index'] for c in cpus)==list(range(4))
       and all(c['target']=='x86_64' for c in cpus), 'QMP CPU list')
    before, after = x['schedstat.before.json'], x['schedstat.after.json']
    tids = {str(c['thread-id']):2*c['cpu-index']+2 for c in cpus}
    ck(len(tids)==4 and before.keys()==after.keys() and len(before)==5 and tids.keys() < before.keys(), 'QMP tids')
    pid, = before.keys()-tids.keys()
    for tid, cpu in {**tids,pid:0}.items():
        a,b = before[tid],after[tid]
        ck(a['cpu']==b['cpu']==cpu and a['affinity']==b['affinity']==[cpu]
           and a['comm']==b['comm']=='qemu-system-x86', 'pinning')
        u,v = [list(map(int,r['schedstat'].split())) for r in (a,b)]
        ck(len(u)==len(v)==3 and u[0]<v[0] and u[1]<=v[1] and u[2]<=v[2], 'running')
    return int(pid), events


def scenario(rows, arm, mode, stat, previous):
    def get(name):
        return [r for r in rows[name] if int(r['m']) == mode]
    tid = nums(get('USER')[0]['tids'])
    roles = [0,1,2] if mode==2 else [0,2]
    ck(len(tid)==len(set(tid))==3 and all(tid[i]>1 for i in roles)
       and (mode==2 or tid[1]==0), 'participants')
    actors, edges = get('ACT'),get('EDGE')
    ck([int(r['r']) for r in actors]==roles and len(edges)==len(roles)-1, 'actor sequence')
    ck(get('END')==[dict(m=str(mode),k=stat['k'],inside='0',fault='0',clean='1')], 'cleanup')
    timed = {}
    spin = arm in ('spin','native')
    for r,row in zip(roles,actors):
        write = int((r==0 and mode!=2) or (r==2 and mode!=1))
        ck(row['k']==stat['k'] and (int(row['tid']),int(row['cpu']),int(row['wr']))==(tid[r],r+1,write), 'object and role')
        base = BASE[r]
        donated = r!=2 and (mode==4 or (mode in (1,3) and not spin) or (mode==2 and arm=='reader'))
        want = base,base,19 if donated else base,19 if mode==4 else base
        ck(int(row['base'])==int(row['final'])==base and nums(row['p'])==want
           and row['blocked']=='0', 'priority restoration')
        ck(nums(row['pc'])==(0,int(spin),int(spin),0), 'preempt count')
        t = nums(row['ts'])
        ck(len(t)==4 and previous<t[0]<=t[1]<=t[2]<=t[3] and t[2]-t[1]<2*10**9, 'actor times')
        timed[r]=t
    active = set(roles[:-1])
    for i,edge in enumerate(edges):
        ns,drop = int(edge['ns']),int(edge['drop'])
        ck(drop in active and edge['k']==stat['k'] and int(edge['n'])==i and int(edge['waiter'])==tid[2], 'waiter')
        ck(all(timed[r][1]<=ns<=timed[r][2] for r in active) and
           all(timed[r][3]<=ns for r in roles[:-1] if r not in active), 'holder overlap')
        if mode==4:
            ck(ns<=timed[0][2]<=timed[0][3]<=timed[2][0], 'outer handoff')
        else:
            ck(max(timed[r][1] for r in active)<=timed[2][0]<=ns<=timed[drop][2]<=timed[2][1], 'handoff')
        priority=[89,79 if mode==2 else -1,19]
        slot=-1
        slots=(0,0)
        if mode==4 or (not spin and mode in (1,3)):
            kind, target=('umount','outer') if mode==4 else ('gate','gate')
            owner,top,gate,count=tid[0],tid[2],tid[0],1<<30
            priority[0]=19
        elif spin:
            kind,target='qrw','gate'
            owner=gate=top=0
            count={1:767,2:256+512*len(active),3:511}[mode]
        elif arm=='writer':
            kind,target='count','count'
            owner,top,gate,count=0,0,tid[2],len(active)
        else:
            kind,target='guard','g'+str(drop)
            owner,top,gate,count=tid[drop],tid[2],tid[2],len(active)
            slot=drop
            slots=tuple(tid[r] if r in active else 0 for r in (0,1))
            priority[drop]=19
        ck(edge['kind']==kind and edge['target']==stat[target] and
           tuple(int(edge[k]) for k in ('owner','top','gate','count'))==(owner,top,gate,count), 'edge target')
        ck(int(edge['slot'])==slot and nums(edge['slots'])==slots, 'guard slots')
        ck(nums(edge['p'])==tuple(priority), 'sample priority')
        active.remove(drop)
    return max(t[3] for t in timed.values())


def serial(raw, arm, key, args):
    acpi='ACPI: Failed to create genetlink family for ACPI event'
    ck(raw.count(acpi)==1, 'ACPI diagnostic')
    ck(not BAD.search(raw.replace(acpi,'')), 'kernel alert')
    ck(re.findall(r'Kernel command line: (.+)',raw)==[args] and raw.count('Linux version 6.18.0 ')==1, 'guest cmdline')
    ck(raw.count("UDF-fs: INFO Mounting volume 'CDROM'")==2, 'mounts')
    rows, flow = defaultdict(list), []
    for line in raw.splitlines():
        token = re.search(r'\b(KA12_[A-Z_]+|KA_UDF_PASS|KA_GUEST_DONE)\b',line)
        if not token:
            continue
        name = token[1].split('_')[-1]
        tokens = line[token.end():].split()
        row = dict(x.split('=',1) for x in tokens)
        ck(len(tokens)==len(row), 'repeated field')
        flow.append(name)
        rows[name].append(row)
    ck(flow==FLOW and raw.rstrip().endswith('\nKA_GUEST_DONE'), 'event stream')
    ck(rows['BOOT']==[dict(id=key,dev='/dev/vda',ro='1')] and
       rows['PASS']==[dict(id=key,unmounts='2')], 'guest ID')
    ck(rows['REJECT']==[dict(errno='22')], 'invalid remount')
    ck([(int(r['i']),r['f'],r['d']) for r in rows['PAIR']]==
       [(1,*A),(2,*B),(3,*B),(6,*B),(7,*A),(8,*A),(1,*B)], 'permissions')
    ck([(r['m'],r['r'],r['tuple']) for r in rows['LOOK']]==
       [('1','2',A[0]),('2','0',A[0]),('2','1',A[1])] and
       len({int(r['ino']) for r in rows['LOOK'] if int(r['ino'])>0})==3, 'inode tuples')
    stats=rows['STAT']
    ck([(int(x['reads']),int(x['writes'])) for x in stats]==
       [(1,0),(3,0),(7,1),(8,2),(12,3),(14,5),(16,7),(512,39),(1,0),(3,0)], 'hook counts')
    for i, r in enumerate(stats):
        ck(r['arm']==arm and r['clean']=='1', 'arm or cleanliness')
        names = ('k','gate','count','g0','g1','outer')
        ck(all(r[x]==stats[0 if i<8 else 8][x] and re.fullmatch('[0-9a-f]{16}',r[x]) for x in names), 'address drift')
        k,g,c,a,b,u = (int(r[x],16) for x in names)
        ck(k and u and u not in (k,g,c,a,b), 'outer')
        if arm in ('reader','writer'):
            ck(g and g!=c and c==k, 'sleeping backend')
        else:
            ck(g==k and not c, 'spin backend')
        ck((a and b and len({a,b,g,c})==4) if arm=='reader' else not(a or b), 'guard addresses')
    for kind in ('START','USER','END'):
        ck([int(r['m']) for r in rows[kind]]==[1,2,3,4], 'mode order')
    last = 0
    for mode in range(1,5):
        last = scenario(rows, arm, mode, stats[0], last)
    burst=rows['BURST'][0]
    ck(burst['mounts']=='32' and all(len(nums(burst[k]))==2 and min(nums(burst[k]))>=0 and
       sum(nums(burst[k]))==248 for k in ('file','dir')), 'burst count')
    return dict(arm=arm,id=key,object=stats[0]['k'],edges=[r['kind'] for r in rows['EDGE']],burst=burst)


def replay(x, folder, arm, key, pin, batch, boot):
    args=identity(x, folder, arm, key, pin, batch, boot)
    pid,events=qmp(x)
    got=serial(x['serial.log'],arm,key,args)
    ck(x['verified.json']==dict(got,file=str(folder/arm/key/'serial.log')), 'recorded summary')
    start,end=x['identity.json']['start'],x['result.json']['end']
    return dict(got,pid=pid,qmp_ns=events,start=start,end=end,
                host_clock_ordered=(start<events[0]<events[1]<end and end-start<90*10**9))


def negatives(x, args):
    errors={}
    def reject(name, changed, reason):
        try:
            replay(changed, *args)
        except ValueError as exc:
            ck(str(exc)==reason, f'wrong reason for {name}: {exc}')
            errors[name]=str(exc)
        else:
            raise RuntimeError('accepted corruption: '+name)
    def change(name, path, value, reason):
        clone=deepcopy(x)
        obj=clone
        for field in path[:-1]:
            obj=obj[field]
        ck(obj[path[-1]]!=value,'ineffective change')
        obj[path[-1]]=value
        reject(name,clone,reason)
    for name,pat,sub,reason in [
        ('id',r'KA12_BOOT id=\S+','KA12_BOOT id=other','guest ID'),
        ('object',r'(KA12_ACT m=1 k=)\w+',r'\g<1>0000000000000000','object and role'),
        ('waiter',r' waiter=\d+',' waiter=0','waiter'),
        ('slot',r' slot=[01]',' slot=-1','guard slots'),
        ('priority',r' p=89,89,19,89',' p=89,89,89,89','priority restoration'),
        ('final',r' final=89',' final=19','priority restoration'),
        ('handoff',r' drop=0 ns=\d+',' drop=0 ns=1','holder overlap'),
        ('target',r' target=\w+',' target=0000000000000000','edge target'),
        ('tuple',r' f=111,222,644',' f=111,444,644','permissions'),
        ('burst',r' file=\d+,\d+',' file=247,0','burst count'),
        ('warning',r'KA_GUEST_DONE','WARNING:\nKA_GUEST_DONE','kernel alert'),
        ('cutoff',r'KA_GUEST_DONE','','event stream')]:
        change(name,['serial.log'],re.sub(pat,sub,x['serial.log'],count=1),reason)
    change('kernel',['identity.json','kernel'],'0'*64,'identity')
    change('exit',['result.json','exit'],1,'QEMU result')
    change('KVM',['qmp.jsonl',6,'return','enabled'],False,'KVM')
    change('disk',['qmp.jsonl',8,'return',0,'inserted','ro'],False,'read-only media')
    change('quit',['qmp.jsonl',15,'data','reason'],'guest-shutdown','QMP shutdown')
    change('response',['qmp.jsonl',8,'id'],5,'reply query-block')
    tid=next(iter(x['schedstat.after.json']))
    change('pin',['schedstat.after.json',tid,'affinity'],[99],'pinning')
    return errors


def main():
    for name, h in PINS.items():
        ck(digest(D/name)==h, name)
    build=(S/'logs/udfbuild01.log').read_text().splitlines()
    warnings=[(i,s) for i,s in enumerate(build,1) if re.search(r'(warning|error):',s,re.I)]
    ck([i for i,_ in warnings]==[5665,7281] and build[5526]=='UDF writer 11110', 'writer warnings')
    for tag in ('udfbuild01','udf03'):
        ck((S/f'logs/{tag}.rc').read_text().strip()=='0','job result')
    images=read(D/'images.json')
    boots={image(arm,images[arm]) for arm in ARM}
    ck(len(boots)==1, 'host boot')
    boot=boots.pop()
    records,initrd,tests=[],{},{}
    counts=defaultdict(Counter)
    for label,arms,n in [('smoke03',list(ARM),1),('paired03',['reader','spin'],19)]:
        folder=D/label
        batch=read(folder/'batch.json')
        ck(batch['complete'] and batch['boots']==n and batch['images']=={k:images[k] for k in arms}, 'job inputs')
        order=[(arm,f"{arm}-{batch['stamp']}-{i:03}") for i in range(1,n+1) for arm in arms]
        ck(batch['passed']==[k for a,k in order] and
           {str(p.relative_to(folder)) for p in folder.glob('*/*/serial.log')}==
           {f'{a}/{k}/serial.log' for a,k in order}, 'boot set')
        for name,h in batch['inputs'].items():
            ck(digest(Path(name))==h,name)
        initrd[label]=cpio(folder)
        for arm,key in order:
            out=folder/arm/key
            raw={f:(out/f).read_bytes() for f in FILES}
            x={f:(json.loads(b) if f.endswith('.json') else [json.loads(z) for z in b.splitlines()]
                 if f.endswith('.jsonl') else b.decode().replace('\r\n','\n')) for f,b in raw.items()}
            args=folder,arm,key,images[arm],batch,boot
            record=replay(x,*args)
            if not tests:
                tests=negatives(x,args)
            ck(not records or record['start']>records[-1]['end'], 'overlapping boots')
            records.append(dict(record,batch=label,sha256={f:sha256(b).hexdigest() for f,b in raw.items()}))
            c=counts[arm]
            burst=record['burst']
            fa,fb=nums(burst['file'])
            da,db=nums(burst['dir'])
            c.update(dict(boots=1,file_A=fa,file_B=fb,dir_A=da,dir_B=db,with_B=int(fb+db>0),remounts=32))
            c.update(record['edges'])
    ck(len({r['normalized'] for r in initrd.values()})==len({r['pid1'] for r in initrd.values()})==1, 'initrd equivalence')
    ck(len(records)==42 and all(len({r[k] for r in records})==42 for k in ('id','pid')), 'boot identity')
    for f in ('serial.log','qmp.jsonl'):
        ck(len({r['sha256'][f] for r in records})==42,'duplicate '+f)
    anomalies=[dict(id=r['id'],qmp_ns=r['qmp_ns'][1]-r['qmp_ns'][0],host_ns=r['end']-r['start'])
               for r in records if not r['host_clock_ordered']]
    print(json.dumps(dict(functional_pass=len(records),host_clock_ordered=len(records)-len(anomalies),
        host_clock_anomalies=anomalies,warning_free=False,negative_fixture=records[0]['id'],rejected=tests,
        acpi_genetlink_failure_boots=len(records),host=boot,counts=counts,initrd=initrd,warnings=warnings,anchors=PINS,images=images,records=records),indent=2))


if __name__=='__main__':
    main()
