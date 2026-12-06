#!/usr/bin/env python3
"""Freeze a three-arm design, boot serially and validate including the common cutoff."""
import argparse,csv,gzip,hashlib,importlib.util,itertools,json,re,shutil,subprocess,sys,uuid
from datetime import datetime,timezone
from pathlib import Path
here=Path(__file__).resolve().parent
root=here.parents[2]
def mod(path,name):
    spec=importlib.util.spec_from_file_location(name,path);obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj);return obj
def need(condition,label):
    if not condition:raise ValueError(label)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v):p.write_text(json.dumps(v,sort_keys=True,indent=2)+'\n')
def cpio_files(data):
    # Compare the bytes of every regular file actually executed, including PID1.
    p=0;files={}
    while True:
        need(data[p:p+6] in (b'070701',b'070702'),'uncompressed newc input')
        h=[int(data[p+6+8*i:p+14+8*i],16) for i in range(13)]
        mode,size,n=h[1],h[6],h[11];p+=110
        name=data[p:p+n-1].decode();need(n>0 and data[p+n-1]==0,'cpio name')
        p=(p+n+3)&~3;body=data[p:p+size];need(len(body)==size,'short cpio body')
        if name=='TRAILER!!!':break
        if mode&0o170000==0o100000:
            name='/'+name.lstrip('/');need(name not in files,'duplicate cpio file')
            files[name]=hashlib.sha256(body).hexdigest()
        p=(p+size+3)&~3
    return files
def recordplan(blocks):
    orders=list(itertools.permutations(['native','off','on'])) if blocks==6 else [('native','off','on')]
    return [dict(block=i,arm=a,stem=f'{i:02d}-{j}-{a}') for i,order in enumerate(orders,1) for j,a in enumerate(order,1)]
def freeze(a):
    out=a.out;out.mkdir(parents=True,exist_ok=False);ip=out/'inputs';ip.mkdir()
    sw=mod(here/'install.py','tu');images={};configs={}
    for mode in ('off','on'):
        d=ip/mode;d.mkdir();b=a.kernels/f'build-{mode}';shutil.copyfile(b/'arch/x86/boot/bzImage',d/'bzImage');shutil.copyfile(b/'.config',d/'config')
        c=dict(re.findall(r'^(CONFIG_\w+)=(.+)$',(d/'config').read_text(),re.M));configs[mode]=c
        need(c.get('CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE')=='y' and c.get('CONFIG_PROJ63_RWSEM_PI')=='y' and not c.get('CONFIG_PROJ63_RWSEM_READER_PI') and not c.get('CONFIG_PROJ63_MUTEX_PI') and (c.get('CONFIG_PROJ63_RWLOCK_PI')=='y')==(mode=='on'),'expected kernel toggles')
        need(c.get('CONFIG_SCHED_CLASS_EXT')=='y' and c.get('CONFIG_DEBUG_INFO_BTF')=='y' and not c.get('CONFIG_PROVE_LOCKING') and not c.get('CONFIG_LOCK_STAT') and c.get('CONFIG_NR_CPUS')=='6','lean six-CPU config')
        for api in ('direct','typed'):
            obj=b/'kernel/locking'/('proj63_rwlock_'+api+'_perf.o')
            # Bind the installed source to each built object and preserve the actual call edges.
            listing=subprocess.check_output(['objdump','-dr',str(obj)],text=True)
            listing=listing.replace(str(obj),obj.name)
            (d/(api+'.objdump.txt')).write_text('ELF SHA256 '+sha(obj)+'\n'+listing)
        images[mode]=dict(kernel=sha(d/'bzImage'),config=sha(d/'config'),release=(b/'include/config/kernel.release').read_text().strip(),image=mode)
    need({k for k in configs['on'].keys()|configs['off'].keys() if configs['on'].get(k)!=configs['off'].get(k)}=={'CONFIG_PROJ63_RWLOCK_PI'},'single-toggle')
    images['native']=images['off']
    s=ip/'source';s.mkdir()
    for name in ('direct','typed'):
        f=a.kernels/'source/kernel/locking'/f'proj63_rwlock_{name}_perf.c';need(f.read_text()==sw.generate(root,name=='typed'),'built TU');shutil.copyfile(f,s/f.name)
    for f in (a.kernels/'source/include/linux/proj63_thread_rwlock.h',a.kernels/'source/kernel/locking/rwsem.c',a.kernels/'source/kernel/locking/rwbase_rt.c',here/'guest-init',here/'bench.py',here/'install.py',here.parent/'auto-reader-perf-vm/stats.py',here.parent/'auto-reader-perf-vm/fixture.c'):
        shutil.copyfile(f,s/f.name)
    shutil.copyfile(a.initrd,ip/'initrd');shutil.copyfile(Path(str(a.initrd)+'.files.json'),ip/'initrd-files.json');guest=json.loads((ip/'initrd-files.json').read_text());need(cpio_files((ip/'initrd').read_bytes())==guest,'actual complete filesystem and binaries')
    need(guest['/init']==sha(here/'guest-init') and guest['/bin/scx_lockcoop']==sha(a.tool),'PID1 and loader in actual input recipe')
    m=dict(id=str(uuid.uuid4()),blocks=a.blocks,plan=recordplan(a.blocks),images=images,inputs={str(f.relative_to(ip)):sha(f) for f in ip.rglob('*') if f.is_file()},mask='12,14,16,18,20,22',qemu_lab=str(a.qemu_lab.resolve()),qemu_tools=str((root/'tests/proj63/mutex-vm').resolve()),frozen=datetime.now(timezone.utc).isoformat(),topology=subprocess.check_output(['lscpu','-p=CPU,CORE,SOCKET,NODE'],text=True),stats_schema='CONFIG = explicit_api,rwlock_pi; neither backend donates to an active reader; public waits, grant cutoff separate from drain')
    m['run_id']=m['id'];write(out/'freeze.json',m);(out/'freeze.sha256').write_text(sha(out/'freeze.json')+'\n')
def manifest(out):
    need(sha(out/'freeze.json')==(out/'freeze.sha256').read_text().strip(),'freeze hash');m=json.loads((out/'freeze.json').read_text());need(m['blocks'] in (1,6) and m['plan']==recordplan(m['blocks']),'balanced plan')
    for n,h in m['inputs'].items():need(sha(out/'inputs'/n)==h,'frozen input '+n)
    return m
def expected(m,r):
    stem=r['stem'];arm=r['arm'];uid=m['id']+'-'+stem;api='direct' if arm=='native' else 'typed'
    return uid,api,'console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.boot_id='+uid+' proj63.rwlock_arm='+arm+' proj63.rwlock_'+api+'_perf=1'
def run(a):
    m=manifest(a.out);sys.path.insert(0,m['qemu_tools']);from run import qemu_command
    for r in m['plan']:
        stem=r['stem'];arm=r['arm'];uid,api,cmd=expected(m,r);d=a.out/stem;d.mkdir();raw=d/'serial.txt'
        q,env,v=qemu_command(Path(m['qemu_lab']),'tcg');q[q.index('-smp')+1]='6,sockets=1,cores=6,threads=1';q[q.index('-m')+1]='1536M'
        k=(a.out/'inputs'/m['images'][arm]['image']/'bzImage').resolve();i=(a.out/'inputs/initrd').resolve()
        q=['taskset','-c',m['mask']]+q+['-kernel',str(k),'-initrd',str(i),'-append',cmd]
        with raw.open('xb') as f:
            try:rc=subprocess.run(q,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,env=env,timeout=150).returncode
            except subprocess.TimeoutExpired:rc='watchdog'
        write(d/'boot.json',dict(id=uid,arm=arm,command=q,exit=rc,kernel=sha(k),initrd=sha(i),serial=sha(raw),qemu=v))
        print(stem,rc,flush=True);need(rc==0 and 'ok=1 rc=0 state=disabled' in raw.read_text(),'guest failed '+stem)
def replay(a):
    m=manifest(a.out);pstats=mod(a.out/'inputs/source/stats.py','frozen_stats');data=[];used=set();flagged=set()
    need({d.name for d in a.out.iterdir() if d.is_dir() and re.match(r'^\d',d.name)}=={r['stem'] for r in m['plan']},'boot directory set')
    for r in m['plan']:
        arm=r['arm'];uid,api,cmd=expected(m,r);d=a.out/r['stem'];meta=json.loads((d/'boot.json').read_text());raw=(d/'serial.txt').read_bytes() if (d/'serial.txt').is_file() else gzip.decompress((d/'serial.txt.gz').read_bytes());h=hashlib.sha256(raw).hexdigest();t=raw.decode();q=meta['command']
        need(meta['exit']==0 and meta['id']==uid and meta['arm']==arm and h not in used and meta['serial']==h and meta['kernel']==m['images'][arm]['kernel'] and meta['initrd']==m['inputs']['initrd'],'boot identity '+uid);used.add(h)
        need(q[:3]==['taskset','-c',m['mask']] and q[-1]==cmd and q[q.index('-smp')+1]=='6,sockets=1,cores=6,threads=1' and q[q.index('-m')+1]=='1536M' and q[q.index('-accel')+1]=='tcg','QEMU command')
        for mark in (f'P63RL_ATTACH id={uid} arm={arm} state=enabled ops=lockcoop',f'P63RL_FEATURES api={api} rwlock_pi={int(arm=="on")} rwsem_pi=1 reader_pi=0',f'P63RL_AFTER id={uid} state=enabled ops=lockcoop',f'P63RL_EXIT id={uid} ok=1 rc=0 state=disabled','reboot: Power down'):need(t.count(mark)==1,'marker '+mark)
        need(not re.search(r'Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|detected stalls',t,re.I),'kernel error')
        need(t.count('LOCKCOOP_READY attached=1')==1,'userspace loader attach handshake')
        transitions=re.findall(r'sched_ext: BPF scheduler "lockcoop" (enabled|disabled \([^\r\n]+\))',t)
        need(transitions==['enabled','disabled (unregistered from user space)'],'SCX must stay online through every work window, then detach voluntarily')
        need(t.index('P63RL_ATTACH ')<t.index('P63RL_AFTER ')<t.index('disabled (unregistered from user space)'),'SCX lifetime and timed workload order')
        totals=re.findall(r'^THREAD_RWLOCK_PI_TOTAL (.+)$',t,re.M);need(len(totals)==1 and not re.search(r'^THREAD_RWLOCK_PI ns=',t,re.M),'summary-only adapter attached')
        counters=dict(re.findall(r'(\w+)=([0-9]+)',totals[0]));need('lost' in counters and 'failed' in counters,'adapter telemetry counters absent')
        if int(counters['lost']) or int(counters['failed']):
            flagged.add(r['block'])
            need(a.telemetry!='strict','adapter telemetry loss/failure '+r['stem'])
        need(set(counters)=={'waits','spin','donated','restored','replaced','slices','lost','failed'},'adapter tally schema')
        need(arm!='native' or all(int(v)==0 for v in counters.values()),'native primitive unexpectedly enters typed observer')
        payload=pstats.decode(t,m,r)
        payload['adapter_counts']=[{k:int(v) for k,v in counters.items()}]
        need(all(x['effective_prio']==(89,84)[x['reader']] for x in payload['latency_readers']),'unexpected reader priority in writer-only PI design')
        readers={(x['index'],x['reader']):x for x in payload['latency_readers']}
        markers={'mid_before_r0_pre':0,'mid_during_r0_unlock_call':0,'mid_after_r0_unlock_return':0}
        for w in payload['latency_raw']:
            lo=readers[w['index'],0];t0=w['mid_start_ns']
            group=('mid_before_r0_pre' if t0<lo['pre_unlock_ns'] else 'mid_during_r0_unlock_call' if t0<lo['unlock_return_ns'] else 'mid_after_r0_unlock_return')
            markers[group]+=1
        need(sum(markers.values())==1024,'R0/M timing partition')
        payload['metrics'].extend(dict(case='latency',scope='writer',metric=k,value=v) for k,v in markers.items())
        w=payload['latency_raw'][-1]
        prev=max(w['unlock_return_ns'],w['mid_end_ns'],*(readers[1023,r]['unlock_return_ns'] for r in (0,1)))
        for win in payload['fair_windows']:
            gap=win['start_ns']-prev
            need(gap>=0,'fairness transition inversion')
            payload['metrics'].append(dict(case=win['case'],scope='setup',metric='preceding_gap_ns',value=gap))
            prev=win['drain_ns']
        for case in ('equal','mixed','equal_paced','mixed_paced'):
            w=[x for x in payload['fair_writers'] if x['case']==case];counts=[x['acquisitions_by_cut'] for x in w];comps=[x['completions_by_cut'] for x in w]
            for key,v in dict(jain_writer_admissions=sum(counts)**2/(3*sum(n*n for n in counts)) if any(counts) else None,zero_service_writers=counts.count(0),min_writer_completions=min(comps),max_writer_gap_ns=max(x['max_no_completion_gap_ns'] for x in w),writers_waiting_at_cut=sum(x['waiting_at_cut'] for x in w)).items():
                payload['metrics'].append(dict(case=case,scope='all_writers',metric=key,value=v))
        data.append((r,payload))
    if a.telemetry=='clean-blocks':data=[v for v in data if v[0]['block'] not in flagged]
    target=a.dest or a.out/'parsed';target.mkdir(parents=True,exist_ok=True);pstats.summarize(target,data,m)
    print('decoded',len(used),'cold boots;',len(data),'included by',a.telemetry,'; blocks with any adapter count fault',sorted(flagged))
if __name__=='__main__':
    p=argparse.ArgumentParser();subs=p.add_subparsers(dest='action',required=True);f=subs.add_parser('freeze')
    for k in ('kernels','initrd','tool','qemu-lab'):f.add_argument('--'+k,type=Path,required=True)
    f.add_argument('--blocks',type=int,choices=[1,6],required=True)
    r=subs.add_parser('replay');r.add_argument('--dest',type=Path);r.add_argument('--telemetry',choices=['strict','retain','clean-blocks'],default='strict')
    for s in (f,r,subs.add_parser('run')):s.add_argument('--out',type=Path,required=True)
    a=p.parse_args();globals()[a.action](a)
