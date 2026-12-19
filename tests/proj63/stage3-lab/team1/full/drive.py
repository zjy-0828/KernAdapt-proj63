#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""#12 same-boot verifier. Local, AI-assisted. Invoked from a frozen batch/src."""
import argparse
import collections
import contextlib
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode=True
T=Path(__file__).resolve().parent
sys.path.insert(0,str(T))
from guest import boot, digest, QEMU, BIOS, ROOT
from monitor import qmp, ck, MEDIA
from udf_check import verify, verify_config, records, BAD

D=T.parent
S=D.parents[2]
ARMS=('reader','spin')
RD=D/'full.cpio'
LEASE=Path.home()/'.cache/kernadapt-proj63/host-heavy.lock'
DEBUG=('DEBUG_KERNEL PROVE_LOCKING PROVE_RAW_LOCK_NESTING DEBUG_RT_MUTEXES DEBUG_SPINLOCK '
       'DEBUG_MUTEXES DEBUG_WW_MUTEX_SLOWPATH DEBUG_RWSEMS DEBUG_LOCK_ALLOC LOCKDEP '
       'DEBUG_ATOMIC_SLEEP DEBUG_PREEMPT PROVE_RCU DETECT_HUNG_TASK_BLOCKER').split()
KEYS=('identity.json','result.json','schedstat.before.json','schedstat.after.json',
      'monotonic.json','qmp.jsonl','serial.log','stderr.log','kmsg.raw')
FLOW=('BOOT STAT PAIR STAT PAIR REJECT PAIR STAT START USER LOOK ACT ACT EDGE END STAT '
      'START USER LOOK LOOK ACT ACT ACT EDGE EDGE END PAIR STAT START USER ACT ACT EDGE END '
      'PAIR STAT START USER ACT ACT EDGE END PAIR STAT BURST STAT STAT PAIR STAT PASS DONE').split()
GUEST_WARN=re.compile(r'\b(warnings?:|BUG:|Oops:|Failed to|failure|panic:)|'
                      r'turning off the locking correctness validator|bad unlock balance|'
                      r'UDF-fs: (?:error|warning)|KA_KMSG_ERROR',re.I)
BUILD_WARN=re.compile(r'\b(?:warnings?|errors?|fatal|clock skew)\b(?!\.o\b)',re.I)


def read(p):
    return json.loads(p.read_text())


def save(p,value):
    with p.open('x') as f:
        f.write(json.dumps(value,indent=2,sort_keys=True)+'\n')


def lease():
    ck(os.path.samefile('/proc/self/fd/9',LEASE),'controller must hold fd 9')
    fcntl.flock(9,fcntl.LOCK_EX | fcntl.LOCK_NB)


def config(path):
    out={}
    for s in path.read_text().splitlines():
        m=re.fullmatch(r'CONFIG_(\w+)=(.*)|# CONFIG_(\w+) is not set',s)
        if m:
            k=m[1] or m[3]
            ck(k not in out,'duplicate '+k)
            out[k]=m[2] or 'n'
    return out


def diff(a,b):
    return {k:[a.get(k),b.get(k)] for k in sorted(a.keys()|b.keys()) if a.get(k)!=b.get(k)}


def inspect():
    subprocess.run(['sha256sum','--quiet','-c','sources.sha256'],cwd=T,check=True)
    ck(digest(MEDIA)=='537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c','UDF medium')
    files=[D/x for x in ('init','full.cpio','list','revision','worktree','functional.sha256',
                  'udf-before.sha256','build.started','build.finished','arms.config.diff','init.build.log',
                  'extract-ikconfig','src/sources.sha256')]
    builds={}
    changes={}
    kernels={}
    for arm in ARMS:
        b=D/arm
        subprocess.run(['sha256sum','--quiet','-c','files.sha256'],cwd=b,check=True)
        ck((b/'checkout').read_bytes()==(D/'revision').read_bytes(),'mixed revisions')
        verify_config(b/'.config',arm)
        before=config(D/(arm+'.before.config'))
        after=config(b/'.config')
        builds[arm]=after
        ck((D/(arm+'.embedded')).read_bytes()==(b/'.config').read_bytes(),'embedded config')
        ck(all(after.get(k)=='y' for k in [*DEBUG,'ACPI','NET','VIRTIO_CONSOLE','IKCONFIG']), 'required config')
        ck(all(after.get(k,'n')=='n' for k in ('NETDEVICES','X86_AMD_PSTATE','PREEMPT_RT')), 'disabled devices')
        ck(before.get('X86_AMD_PSTATE')=='y' and before.get('NET')=='n', 'u01 baseline')
        changes[arm]=diff(before,after)
        for k in before:
            if re.match(r'(?:PROJ63_|PROVE_|LOCKDEP|DEBUG_(?:LOCK|RW|RT|MUTEX|PREEMPT|ATOMIC|SPIN)|PREEMPT|DETECT_HUNG)',k):
                ck(before[k]==after.get(k),'debug/PI drift '+k)
        symbols=(b/'System.map').read_text()
        for k in ('ka12_control','ka12_hook','udf_reconfigure','virtblk_probe','virtio_pci_probe','genl_register_family'):
            ck(re.search(r' [Tt] '+k+r'(?:\.\S+)?$',symbols,re.M),'symbol '+k)
        kernels[arm]=digest(b/'bzImage')
        files += [b/x for x in ('checkout','boot-id','files.sha256','.config','bzImage','System.map','built')]
        files += [D/(arm+s) for s in ('.before.config','.embedded','.config.diff','.restored','.build.log')]
    between=diff(builds['reader'],builds['spin'])
    ck(set(between)=={'PROJ63_RWLOCK_PI','PROJ63_RWLOCK_READER_PI'} and
       kernels['reader']!=kernels['spin'],'arm differences')
    warnings=[]
    for path in sorted(D.glob('*.build.log')):
        warnings.extend(dict(file=path.name,line=i,text=s) for i,s in enumerate(
            path.read_text(errors='replace').splitlines(),1) if BUILD_WARN.search(s))
    return dict(build_warnings=warnings,baseline_changes=changes,arm_changes=between,lock_debug=DEBUG,
                kernels=kernels,initrd=digest(RD),media=digest(MEDIA),qemu=digest(QEMU),bios=digest(BIOS),
                inputs={str(p.relative_to(D)):digest(p) for p in files})


def logging_report(out):
    result={'kernel_warnings':[], 'user_messages':0, 'other_user_alerts':[],
            'serial_alerts':[], 'bytes':0, 'records':0, 'errors':[]}
    raw=(out/'kmsg.raw').read_bytes() if (out/'kmsg.raw').is_file() else b''
    text=(out/'serial.log').read_text(errors='replace') if (out/'serial.log').is_file() else ''
    result['bytes']=len(raw)
    result['serial_alerts']=[s for s in text.splitlines() if BAD.search(s) or GUEST_WARN.search(s)]
    matches=list(re.finditer(rb'(?m)^(\d+),(\d+),(\d+),([c-])(?:,[^;\n]*)?;',raw))
    if not matches or matches[0].start()!=0 or not raw.endswith(b'\n'):
        result['errors'].append('missing first or last record')
    result['records']=len(matches)
    for i,m in enumerate(matches):
        pri,seq=int(m[1]),int(m[2])
        if seq!=i:
            result['errors'].append(f'sequence {seq} at {i}')
        end=matches[i+1].start() if i+1<len(matches) else len(raw)
        body=raw[m.end():end].decode('utf-8',errors='replace').rstrip('\n')
        if pri<=4:
            result['kernel_warnings'].append(dict(level=pri,sequence=seq,message=body))
        elif pri>=8:
            result['user_messages']+=1
            # PID 1 writes its records through /dev/kmsg using LOG_USER.
            if pri%8<=4 and not re.match(r'KA12_(?:BOOT|PAIR|REJECT|START|USER|LOOK|BURST) |KA_UDF_PASS ',body):
                result['other_user_alerts'].append(dict(priority=pri,sequence=seq,message=body))
    markers=re.findall(r'(?m)^KA_KMSG records=(\d+) bytes=(\d+) warnings=(\d+)$',text)
    if markers!=[(str(len(matches)),str(len(raw)),str(len(result['kernel_warnings'])))]:
        result['errors'].append('guest and file counts')
    if raw.count(b'Linux version 6.18.')!=1 or raw.count(b'KA_UDF_PASS id='+out.name.encode()+b' unmounts=2')!=1:
        result['errors'].append('unbounded log or missing PASS')
    return result


def extra(raw,arm,object_id):
    rows=records(raw)
    flow=re.findall(r'\b(?:KA12_|KA_UDF_|KA_GUEST_)(\w+)',raw)
    ck(flow==FLOW,'UDF flow')
    order=re.findall(r'\b(KA12_BOOT|KA12_STAT|KA_OPS_STAT|KA_OPS|KA12_PAIR|KA_UDF_PASS|KA_KMSG|KA_GUEST_DONE)\b',raw)
    ck(order[:6]==['KA12_BOOT','KA12_STAT','KA_OPS','KA_OPS','KA_OPS_STAT','KA12_PAIR']
       and order[-3:]==['KA_UDF_PASS','KA_KMSG','KA_GUEST_DONE'],'integrated order')
    st=rows['STAT'][0]
    note=re.findall(r'\bKA_OPS_STAT (.*)',raw)
    ck(note==[f'arm={arm} k={object_id} reads={st["reads"]} writes={st["writes"]} clean=1 debug=1'],
       'post-op snapshot')
    events=re.findall(r'\bKA_OPS (.*)',raw)
    ck(len(events)==2,'op count')
    result=[]
    last=0
    for i,line in enumerate(events):
        fields=line.split()
        names='lock write holder waiter prio rc ns retry clean kind target owner top high blocked tries kill_ok observed signal'
        ck([x.partition('=')[0] for x in fields]==names.split(),'ops fields')
        row=dict(x.split('=',1) for x in fields)
        lo,hi=int(row['holder']),int(row['waiter'])
        ck(lo!=hi and min(lo,hi)>1 and row['lock']==object_id and row['write']==str(i),'task and lock')
        ck(row['rc']=='-4' and row['retry']==row['clean']=='1' and row['kill_ok']=='0' and
           row['tries']==('0,0,0,1,1' if i else '-1,0,0,1,1'),'try and killable')
        ck(row['high']=='19,19' and row['blocked']=='0' and
           row['prio']==('89,19,89' if arm=='reader' else '89,89,89'),'PI and restoration')
        if arm=='reader':
            want=('gate' if i else 'guard',st['gate' if i else 'g0'],lo,hi)
        else:
            want=('retry',object_id,0,0)
        ck((row['kind'],row['target'],int(row['owner']),int(row['top']))==want,'PI target')
        seen,signal,ns=(int(row[x]) for x in ('observed','signal','ns'))
        ck(last<seen<=signal and 0<ns<5*10**9,'signal ordering')
        last=signal+ns
        result.append(row)
    ck(last<min(int(a['ts'].split(',')[0]) for a in rows['ACT']),'optional before UDF')
    return result


def parameters(key):
    return 'udf.ka_diag=1 ka_udf_id='+key


def needed(key):
    return ['KA_UDF_PASS id='+key+' unmounts=2','KA_OPS_STAT ','KA_KMSG records=','KA_GUEST_DONE']


def one(out,arm,seal,report):
    key=out.name
    ck(not any(report[k] for k in ('kernel_warnings','other_user_alerts','serial_alerts','errors')),
       'warnings or incomplete kmsg')
    x={k:read(out/k) for k in KEYS if k.endswith('.json')}
    x['qmp.jsonl']=[json.loads(s) for s in (out/'qmp.jsonl').read_text().splitlines()]
    a,r,m=x['identity.json'],x['result.json'],x['monotonic.json']
    pid,events=qmp(x)
    cmd=[str(QEMU),'-machine','pc,accel=kvm','-cpu','host','-S','-smp','4','-m','768M',
         '-nodefaults','-no-reboot','-display','none','-nic','none','-L',str(ROOT/'usr/share/qemu'),
         '-bios',str(BIOS),'-qmp','stdio','-serial','file:serial.log',
         '-drive',f'if=none,id=udfdisk,file={MEDIA},readonly=on,format=raw',
         '-device','virtio-blk-pci,drive=udfdisk','-device','virtio-serial-pci,id=kalog',
         '-chardev','file,id=kmsg,path=kmsg.raw','-device','virtserialport,bus=kalog.0,nr=1,chardev=kmsg,name=ka.kmsg',
         '-kernel',str(D/arm/'bzImage'),'-initrd',str(RD),'-append',
         'console=ttyS0,115200 loglevel=7 panic=-1 printk.devkmsg=on '+parameters(key)]
    ck(a['cmd']==cmd and a['cpus']==4 and a['timeout']==90 and a['required']==needed(key) and
       a['ok'] is False and a['kernel']==seal['kernels'][arm] and
       all(a[k]==seal[k] for k in ('bios','media','initrd','qemu')), 'identity')
    ck(r==dict(a,ok=True,exit=0,end=r['end']) and (out/'stderr.log').stat().st_size==0,'exit')
    ck(m['clock']=='CLOCK_MONOTONIC' and m['boot']==a['boot'] and
       0<m['start']<m['end']<m['start']+91*10**9,'elapsed time')
    raw=(out/'serial.log').read_text()
    ck(re.findall(r'Kernel command line: (.*)',raw)==[cmd[-1]] and raw.rstrip().endswith('\nKA_GUEST_DONE'),
       'guest command or completion')
    ck(raw.count("UDF-fs: INFO Mounting volume 'CDROM'")==2,'two mounts')
    serial=verify(out/'serial.log',arm,key)
    serial['ops']=extra(raw,arm,serial['object'])
    # Preserve both sources independently. Compare every measurement record.
    port=(out/'kmsg.raw').read_bytes().decode(errors='replace')
    tags=r'\b(?:KA12_\w+|KA_OPS(?:_STAT)?|KA_UDF_PASS) [^\n]*'
    ck(re.findall(tags,raw)==re.findall(tags,port),'serial vs kmsg')
    return dict(boot=key,arm=arm,pid=pid,monotonic=m,host_clock_ordered=a['start']<events[0]<events[1]<r['end'],
                host_ns=r['end']-a['start'],qmp_ns=events[1]-events[0],observations=serial,
                sha256={k:digest(out/k) for k in KEYS})


def main():
    p=argparse.ArgumentParser(description=__doc__)
    action=p.add_mutually_exclusive_group()
    action.add_argument('--seal',action='store_true')
    action.add_argument('--run',action='store_true')
    action.add_argument('--replay',action='store_true')
    p.add_argument('--retry',action='store_true',help='retain failed attempts and try a new boot')
    p.add_argument('--pairs',type=int,choices=range(1,21),default=20)
    args=p.parse_args()
    ck(D.parent==S/'team1/full' and T.name=='src','batch path')
    if args.run or args.seal:
        lease()
    if args.retry and not args.run:
        p.error('--retry requires --run')
    if args.seal:
        seal=inspect()
        save(D/'seal.json',seal)
        save(D/'build-warnings.json',seal['build_warnings'])
        print('sealed',D,'build warnings:',len(seal['build_warnings']),file=sys.stderr)
        return
    ck((D/'build.rc').read_text().strip()=='0','incomplete build')
    seal=read(D/'seal.json')
    ck(inspect()==seal,'build inputs changed')
    good=[]
    rejected=[]
    incomplete=[]
    all_warnings={}
    history=D/'boots'
    requested=[(arm,i) for i in range(1,args.pairs+1) for arm in (ARMS if i%2 else ARMS[::-1])]
    for arm,i in requested:
        prefix=f'{D.name}-{arm}-{i:02d}-'
        prior=sorted(history.glob(prefix+'*'))
        accepted=[]
        for index in range(len(prior)+1):
            new=index==len(prior)
            if new and (accepted or not args.run or (prior and not args.retry)):
                break
            out=history/(prefix+f'{index+1:03d}')
            err=None
            if new:
                print('starting',out.name,file=sys.stderr,flush=True)
                try:
                    with contextlib.redirect_stdout(sys.stderr):
                        boot(out,D/arm/'bzImage',RD,4,parameters(out.name),needed(out.name),90,MEDIA)
                except Exception:
                    err=traceback.format_exc()
            else:
                ck(out==prior[index],'attempt directory sequence')
            log=logging_report(out)
            all_warnings[out.name]=log
            if new:
                save(out/'warnings.json',log)
            try:
                ck(not err,err)
                entry=one(out,arm,seal,log)
                if (out/'verified.json').exists():
                    ck(read(out/'verified.json')==entry,'verification drift')
                elif args.run:
                    save(out/'verified.json',entry)
                if (out/'warnings.json').exists():
                    ck(read(out/'warnings.json')==log,'diagnostic drift')
                accepted.append(entry)
            except Exception as exc:
                rejected.append(dict(boot=out.name,error=str(exc)))
                if new:
                    save(out/'rejection.json',rejected[-1])
                    print('rejected',out.name,str(exc),file=sys.stderr)
        ck(len(accepted)<=1,'multiple successes for one slot')
        if not accepted:
            incomplete.append(prefix)
            if args.run:
                break
        else:
            good.extend(accepted)
    ck(len({r['sha256']['serial.log'] for r in good})==len(good) and
       len({r['sha256']['qmp.jsonl'] for r in good})==len(good),'duplicate guest logs')
    for arm in ARMS:
        ck(len({r['sha256']['kmsg.raw'] for r in good if r['arm']==arm})==
           sum(r['arm']==arm for r in good),'duplicate kmsg')
    by_host=collections.defaultdict(list)
    for r in good:
        m=r['monotonic']
        by_host[m['boot']].append((m['start'],m['end']))
    for intervals in by_host.values():
        ordered=sorted(intervals)
        ck(all(a[1]<b[0] for a,b in zip(ordered,ordered[1:])), 'overlap on same host boot')
    wall=[x['boot'] for x in good if not x['host_clock_ordered']]
    complete=len(good)==2*args.pairs and not incomplete
    clean=complete and not rejected and not seal['build_warnings']
    summary=dict(pairs_requested=args.pairs,counts=dict(collections.Counter(r['arm'] for r in good)),
                 complete=complete,strict_20_each=bool(clean and args.pairs==20),
                 failed_or_interrupted=rejected,missing=incomplete,wall_clock_anomalies=wall,
                 build_warnings=seal['build_warnings'],guest_logs=all_warnings,results=good,
                 manifest=digest(D/'seal.json'))
    if args.run:
        save(D/f'review-{time.time_ns()}.json',summary)
    print(json.dumps(summary,indent=2,sort_keys=True))
    if not complete:
        raise SystemExit(1)
    if not clean:
        raise SystemExit(2)


if __name__=='__main__':
    main()
