#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only independent UDF #12 audit. Use python3 -IB check.py.
No driver/validator imports, subprocesses, compilation, guests or temp files.
"""
from collections import Counter,defaultdict
from hashlib import sha256
from pathlib import Path
import json,re

HERE=Path(__file__).resolve().parent
D=HERE.parent/'pair02'
S=D.parents[2]
F=S/'logs/verify01/full.json'
MEDIA=S/'results/stage3.udf'
BOOTFILES='identity.json result.json serial.log stderr.log kmsg.raw qmp.jsonl monotonic.json schedstat.before.json schedstat.after.json'.split()
ARMS=('reader','spin')
FLOW=('BOOT STAT KA_OPS KA_OPS KA_OPS_STAT PAIR STAT PAIR REJECT PAIR STAT '
      'START USER LOOK ACT ACT EDGE END STAT START USER LOOK LOOK ACT ACT ACT EDGE EDGE END PAIR STAT '
      'START USER ACT ACT EDGE END PAIR STAT START USER ACT ACT EDGE END PAIR STAT BURST STAT STAT PAIR STAT KA_UDF_PASS').split()
A=('111,222,644','111,222,755')
B=('333,444,640','333,444,750')
measures=defaultdict(list)
totals=defaultdict(Counter)
pri=Counter()


def check(c,why):
    if not c:
        raise ValueError(why)


def read(p):
    return json.loads(p.read_text())


def hashfile(p):
    return sha256(p.read_bytes()).hexdigest()


def ints(row,k):
    return tuple(map(int,row[k].split(',')))


def checksums(root,name):
    for s in (root/name).read_text().splitlines():
        h,f=s.split()
        check(hashfile(root/f)==h,'file changed '+f)


def inputs():
    f=read(F)
    seal=read(D/'seal.json')
    check(hashfile(F)==hashfile(D/'review-1797728303145536836.json')==
          '968b0b054b4e8daadaacbeb7b175ec2505a114f6b0bb77aa80212702f5434adb','report pin')
    check(f['manifest']==hashfile(D/'seal.json') and f['complete'] and f['strict_20_each'] and
          f['counts']=={'spin':20,'reader':20} and not any(f[k] for k in
          ('wall_clock_anomalies','build_warnings','missing','failed_or_interrupted')),'summary fields')
    for name,h in seal['inputs'].items():
        check(hashfile(D/name)==h,'seal '+name)
    checksums(D/'src','sources.sha256')
    check((D/'build.rc').read_text().strip()=='0' and not read(D/'build-warnings.json'),'build rc')
    check(hashfile(MEDIA)==seal['media'] and (D/'full.cpio').read_bytes().count((D/'init').read_bytes())==1,'media or init')
    flags={}
    for arm in ARMS:
        path=D/arm
        checksums(path,'files.sha256')
        check((path/'.config').read_bytes()==(D/(arm+'.embedded')).read_bytes() and
              hashfile(path/'bzImage')==seal['kernels'][arm],'embedded and kernel')
        check((path/'checkout').read_bytes()==(D/'revision').read_bytes(),'revision')
        flags[arm]=dict(re.findall(r'(?m)^CONFIG_(\w+)=(.+)$',(path/'.config').read_text()))
        check(not re.search(r'(?i)\b(?:error|warning|fatal)\s*:|clock skew',(D/(arm+'.build.log')).read_text()),'build warning')
        for k in seal['lock_debug']+['PROJ63_UDF_CRED_RWLOCK','SMP','X86_64','NET','VIRTIO_CONSOLE',
                                     'PROJ63_RWSEM_PI','PROJ63_MUTEX_PI','PROJ63_RWSEM_READER_PI']:
            check(flags[arm].get(k)=='y',k)
        for k in ('SCHED_MC_PRIO','X86_AMD_PSTATE','NETDEVICES','PREEMPT_RT'):
            check(k not in flags[arm],k)
    check(set(flags['reader'].items())^set(flags['spin'].items())==
          {('PROJ63_RWLOCK_PI','y'),('PROJ63_RWLOCK_READER_PI','y')} and
          'PROJ63_RWLOCK_PI' in flags['reader'],'pair changes')
    return f,seal


def host(p,item,seal):
    k=p.name
    arm=item['arm']
    check(item['sha256']=={f:hashfile(p/f) for f in BOOTFILES} and
          read(p/'verified.json')==item and not (p/'stderr.log').stat().st_size,'raw file identity')
    a,r,m=map(read,(p/'identity.json',p/'result.json',p/'monotonic.json'))
    check(r==dict(a,ok=True,exit=0,end=r['end']) and a['ok'] is False and
          r['end']-a['start']==item['host_ns']>0 and a['cpus']==4,'host result')
    check(m==item['monotonic'] and m['boot']==a['boot']==seal['inputs'][arm+'/boot-id'] and
          m['clock']=='CLOCK_MONOTONIC' and 0<m['end']-m['start']<=91*10**9,'monotonic')
    check(a['kernel']==seal['kernels'][arm] and all(a[n]==seal[n] for n in ('media','bios','qemu','initrd')),'host inputs')
    cmd=a['cmd']
    for option,val in [('-kernel',str(D/arm/'bzImage')),('-initrd',str(D/'full.cpio')),('-nic','none'),
                       ('-machine','pc,accel=kvm'),('-smp','4'),('-qmp','stdio'),
                       ('-drive',f'if=none,id=udfdisk,file={MEDIA},readonly=on,format=raw')]:
        check(cmd.count(option)==1 and cmd[cmd.index(option)+1]==val,option)
    check(cmd[-2]=='-append' and cmd[-1].endswith('udf.ka_diag=1 ka_udf_id='+k),'guest parameters')
    q=[json.loads(s) for s in (p/'qmp.jsonl').read_text().splitlines()]
    requests='qmp_capabilities query-status query-kvm query-block query-cpus-fast cont quit'.split()
    check(len(q)==17 and 'QMP' in q[0],'qmp length')
    for i,j in enumerate([1,3,5,7,9,11,14]):
        reply=q[j+1+(i>=5)]
        check(q[j]==dict(execute=requests[i],id=i+1,arguments={}) and reply['id']==i+1 and
              set(reply)=={'return','id'},'request/reply')
    check(q[4]['return']['status']=='prelaunch' and not q[4]['return']['running']
          and q[6]['return']==dict(enabled=True,present=True),'KVM')
    drive,=q[8]['return']
    d=drive['inserted']
    check(d['file']==d['image']['filename']==str(MEDIA) and d['ro'] and d['drv']=='raw' and
          d['image']['virtual-size']==MEDIA.stat().st_size and drive['device']=='udfdisk','read-only')
    check(q[12]['event']=='RESUME' and q[15]['event']=='SHUTDOWN' and
          q[15]['data']==dict(guest=False,reason='host-qmp-quit'),'qmp termination')
    ts=[v['timestamp']['seconds']*10**9+v['timestamp']['microseconds']*1000 for v in (q[12],q[15])]
    check(a['start']<ts[0]<ts[1]<r['end'] and ts[1]-ts[0]==item['qmp_ns'],'transport timing')
    pins={str(t['thread-id']):2+2*t['cpu-index'] for t in q[10]['return'] if t['target']=='x86_64'}
    pins[str(item['pid'])]=0
    pre,post=map(read,(p/'schedstat.before.json',p/'schedstat.after.json'))
    check(set(pins.values())=={0,2,4,6,8} and len(pins)==5 and pins.keys()==pre.keys()==post.keys(),'cpu set')
    for tid,cpu in pins.items():
        check(pre[tid]['affinity']==post[tid]['affinity']==[cpu] and
              int(pre[tid]['schedstat'].split()[0])<int(post[tid]['schedstat'].split()[0]),'pin or elapsed')
    return cmd[-1]


def capture(p,args,summary):
    s=(p/'serial.log').read_text()
    b=(p/'kmsg.raw').read_bytes()
    events=[]
    lines=re.findall(rb'(?m)^(\d+),(\d+),\d+,[^;\n]+;([^\n]*)',b)
    users=0
    for idx,(priority,seq,text) in enumerate(lines):
        code=int(priority)
        check(int(seq)==idx and code in (5,6,7,12),'record sequence or severity')
        pri[code]+=1
        if code==12:
            users+=1
            check(text.startswith((b'KA12_BOOT ',b'KA12_PAIR ',b'KA12_START ',b'KA12_USER ',b'KA12_REJECT ',
                                   b'KA12_LOOK ',b'KA12_BURST ',b'KA_UDF_PASS ')),'user message')
        if text.startswith(b'KA'):
            events.append(text.decode())
    check(len(b)==summary['bytes'] and len(lines)==summary['records'] and users==summary['user_messages']==22 and
          read(p/'warnings.json')==summary and not any(summary[n] for n in
          ('kernel_warnings','serial_alerts','errors','other_user_alerts')),'log totals')
    check(s.rstrip().endswith(f'\nKA_KMSG records={len(lines)} bytes={len(b)} warnings=0\nKA_GUEST_DONE') and
          s.count('KA_GUEST_DONE')==1 and s.count('Linux version 6.18.0 ')==1 and
          re.findall(r'Kernel command line: (.+)',s)==[args] and s.count("UDF-fs: INFO Mounting volume 'CDROM'")==2,'boot stream')
    check(not re.search(r'\b(?:BUG:|Oops:|Call Trace:|WARNING:|Kernel panic|FAIL|KA12_BAD|KA12_CTL_ERROR|scheduling while atomic)',s),'alerts')
    check(events==re.findall(r'\bKA(?:12_\w+|_OPS(?:_STAT)?|_UDF_PASS) [^\n]*',s),'serial/kmsg divergence')
    rows=defaultdict(list)
    flow=[]
    for line in events:
        tag,*fields=line.split()
        tag=tag.removeprefix('KA12_')
        row=dict(field.split('=',1) for field in fields)
        check(len(row)==len(fields),'field collision')
        rows[tag].append(row)
        flow.append(tag)
    check(flow==FLOW and rows['BOOT']==[dict(id=p.name,dev='/dev/vda',ro='1')] and
          rows['KA_UDF_PASS']==[dict(id=p.name,unmounts='2')],'event sequence')
    return rows


def verify(rows,item):
    arm,key=item['arm'],item['boot']
    enabled=arm=='reader'
    counts=totals[arm]
    counts['boots']+=1
    stat=rows['STAT'][0]
    addr=stat['k']
    check([ints(r,'tids') for r in rows['USER']] and len(rows['ACT'])==9,'actor count')
    check([(int(r['reads']),int(r['writes'])) for r in rows['STAT']]==
          [(1,0),(3,0),(7,1),(8,2),(12,3),(14,5),(16,7),(512,39),(1,0),(3,0)],'counter sequence')
    for i,r in enumerate(rows['STAT']):
        check(r['arm']==arm and r['clean']=='1' and all(r[k]==rows['STAT'][0 if i<8 else 8][k]
              for k in ('k','gate','g0','g1','count','outer')),'object identity')
        public,gate,g0,g1,num,outer=(int(r[k],16) for k in ('k','gate','g0','g1','count','outer'))
        check(public and outer and outer!=public,'object addresses')
        if enabled:
            check(public==num and gate and g0 and g1 and len({public,gate,g0,g1,outer})==5,'reader lock')
        else:
            check(gate==public and not (g0 or g1 or num),'spin lock')
    check(rows['KA_OPS_STAT']==[dict(arm=arm,k=addr,reads='1',writes='0',clean='1',debug='1')],'post ops')
    check(rows['REJECT']==[dict(errno='22')] and [(int(r['i']),r['f'],r['d']) for r in rows['PAIR']]==
          [(1,*A),(2,*B),(3,*B),(6,*B),(7,*A),(8,*A),(1,*B)],'remount')
    check([(r['m'],r['r'],r['tuple']) for r in rows['LOOK']]==
          [('1','2',A[0]),('2','0',A[0]),('2','1',A[1])] and
          len({int(r['ino']) for r in rows['LOOK'] if int(r['ino'])>0})==3,'lookup result')
    burst=rows['BURST'][0]
    check(burst['mounts']=='32','background count')
    counts['background_remounts']+=32
    seen_b=False
    for kind in ('file','dir'):
        a,b=ints(burst,kind)
        check(a+b==248 and min(a,b)>=0,'burst total')
        counts[kind+'_A']+=a
        counts[kind+'_B']+=b
        seen_b|=b>0
    counts['boots_with_B']+=int(seen_b)
    end=0
    for write,r in enumerate(rows['KA_OPS']):
        lo,hi=int(r['holder']),int(r['waiter'])
        check(r['lock']==addr and lo!=hi and min(lo,hi)>1 and int(r['write'])==write,'extra identity')
        check(ints(r,'tries')==((0 if write else -1),0,0,1,1) and
              r['rc']=='-4' and r['retry']==r['clean']=='1' and r['kill_ok']=='0','try/cancel')
        check(r['high']=='19,19' and r['blocked']=='0' and
              ints(r,'prio')==(89,19 if enabled else 89,89),'extra restore')
        want=(('gate' if write else 'guard'),stat['gate' if write else 'g0'],lo,hi) if enabled else ('retry',addr,0,0)
        check((r['kind'],r['target'],int(r['owner']),int(r['top']))==want,'cancel edge')
        start,sig,ns=map(int,(r['observed'],r['signal'],r['ns']))
        check(end<start<=sig and 0<ns<5_000_000_000,'cancel timing')
        end=sig+ns
        measures[arm+('_cancel_write_holder' if write else '_cancel_read_holder')].append((ns,key))
        counts.update(dict(cancelled=1,read_try_ok=1,read_try_busy=write,write_try_ok=1,
                           write_try_busy=2,killable_later_ok=1))
    for name in ('START','END','USER'):
        check([r['m'] for r in rows[name]]==list('1234'),'order')
    for m in (1,2,3,4):
        roles=(0,1,2) if m==2 else (0,2)
        tids=ints(rows['USER'][m-1],'tids')
        check(len(set(tids))==3 and all(tids[r]>1 for r in roles) and (m==2 or tids[1]==0),'participant ids')
        times={}
        for r in [v for v in rows['ACT'] if int(v['m'])==m]:
            role=int(r['r'])
            write=(m!=2) if role<2 else (m!=1)
            check(r['k']==addr and (int(r['tid']),int(r['cpu']),int(r['wr']))==
                  (tids[role],role+1,int(write)),'actor role')
            base=(89,79,19)[role]
            boost=role!=2 and (enabled or m==4)
            check(int(r['base'])==int(r['final'])==base and r['blocked']=='0' and
                  ints(r,'p')==(base,base,19 if boost else base,19 if m==4 else base) and
                  ints(r,'pc')==(0,int(not enabled),int(not enabled),0),'actor restore')
            times[role]=ints(r,'ts')
            a,b,c,d=times[role]
            check(end<a<=b<=c<=d and c-b<2_000_000_000,'task ordering')
            counts['actors']+=1
        check(tuple(times)==roles,'role list')
        active=set(roles[:-1])
        for n,e in enumerate(v for v in rows['EDGE'] if int(v['m'])==m):
            drop,t=int(e['drop']),int(e['ns'])
            check(e['k']==addr and int(e['waiter'])==tids[2] and int(e['n'])==n and drop in active,'waiter')
            check(all(times[r][1]<=t<=times[r][2] for r in active) and
                  all(times[r][3]<=t for r in set(roles[:-1])-active),'release sequencing')
            if m==4:
                check(t<=times[0][2]<=times[0][3]<=times[2][0],'outer wait')
                measures[arm+'_outer_sample_to_credential'].append((times[2][0]-t,key))
            else:
                check(max(times[r][1] for r in active)<=times[2][0]<=t<=times[drop][2]<=times[2][1],'handoff')
            p=[89,79 if m==2 else -1,19]
            slot=-1
            slots=(0,0)
            if m==4 or (enabled and m!=2):
                kind,target=('umount','outer') if m==4 else ('gate','gate')
                owner,top,gate,num=tids[0],tids[2],tids[0],1<<30
                p[0]=19
            elif enabled:
                kind,target='guard','g'+str(drop)
                owner,top,gate,num=tids[drop],tids[2],tids[2],len(active)
                slot=drop
                slots=tuple(tids[i] if i in active else 0 for i in (0,1))
                p[drop]=19
            else:
                kind,target='qrw','gate'
                owner=top=gate=0
                num={1:767,2:256+len(active)*512,3:511}[m]
            check(e['kind']==kind and e['target']==stat[target] and
                  tuple(int(e[k]) for k in ('owner','top','gate','count','slot'))==(owner,top,gate,num,slot)
                  and ints(e,'slots')==slots and ints(e,'p')==tuple(p),'edge evidence')
            active.remove(drop)
            counts['m%d_%s'%(m,kind)]+=1
            if kind=='guard' and n==0:
                counts['first_guard_'+str(drop)]+=1
        check(not active and rows['END'][m-1]==dict(m=str(m),k=addr,inside='0',fault='0',clean='1'),'clean')
        if m!=4:
            measures[arm+f'_m{m}_waiter_before_to_inside'].append((times[2][1]-times[2][0],key))
        end=max(v[-1] for v in times.values())
    check(item['observations']==dict(arm=arm,id=key,file=str(D/'boots'/key/'serial.log'),burst=burst,
          edges=[e['kind'] for e in rows['EDGE']],object=addr,ops=rows['KA_OPS']),'reported fields')


def main():
    report,seal=inputs()
    order=[f'pair02-{arm}-{n:02d}-001' for n in range(1,21) for arm in (ARMS if n%2 else ARMS[::-1])]
    check([r['boot'] for r in report['results']]==order and set(order)==set(report['guest_logs'])==
          {p.name for p in (D/'boots').iterdir()},'job set and order')
    check(len({v['pid'] for v in report['results']})==40,'QEMU pid')
    for name in ('qmp.jsonl','kmsg.raw','serial.log'):
        check(len({v['sha256'][name] for v in report['results']})==40,'repeated log')
    last=0
    for item in report['results']:
        key=item['boot']
        p=D/'boots'/key
        args=host(p,item,seal)
        check(last<item['monotonic']['start'],'overlap')
        last=item['monotonic']['end']
        logs=capture(p,args,report['guest_logs'][key])
        verify(logs,item)
    ranges={k:dict(n=len(v),min_ns=min(v)[0],max_ns=max(v)[0],max_boot=max(v)[1])
            for k,v in sorted(measures.items())}
    print(json.dumps(dict(boots=40,counts=totals,severity=pri,raw_records=sum(pri.values()),
         kernel_records=sum(pri[k] for k in pri if k<8),kernel_warnings=0,intervals=ranges,
         revision=(D/'revision').read_text().strip(),report_sha256=hashfile(F),seal_sha256=hashfile(D/'seal.json'),
         kernel_sha256=seal['kernels'],medium_sha256=seal['media'],initrd_sha256=seal['initrd']),indent=2))


if __name__=='__main__':
    main()
