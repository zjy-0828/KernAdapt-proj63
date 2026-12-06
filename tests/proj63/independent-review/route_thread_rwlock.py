#!/usr/bin/env python3
"""Independent replay of public typed-lock events and fixed-load cold boots (stage 4)."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import itertools
import json
from pathlib import Path
import re
import statistics
from types import SimpleNamespace

import reader_perf_serial as base


def require(ok, *why):
    if not ok:
        raise ValueError(why)


def frozen_file(root, name, expected):
    tree=root/'inputs'
    return tree/name if tree.is_dir() else root.parent/'objects'/expected

def check_vm(meta, serial, timing):
    q=meta['command']
    require(q[:3]==['taskset','-c','12,14,16,18,20,22'] and q[q.index('-accel')+1]=='tcg'
            and q[q.index('-smp')+1]=='6,sockets=1,cores=6,threads=1' and q[q.index('-m')+1]=='1536M',
            'QEMU command or WSL CPU mask')
    if timing:
        marker='P63AP_BOOT id='+meta['id']+' release=6.18.0 online=0-5 clock=hpet rt=-1 period=1000000'
        require(serial.count(marker)==1 and serial.count('P63AP_END id='+meta['id']+' clock=hpet')==1,meta['id'],'clock, RT budget or vCPU inventory')

def kernel_configs(root, fr):
    values={}
    for arm in ('off','on'):
        key=arm+'/config';path=frozen_file(root,key,fr['inputs'][key]);text=path.read_text()
        cfg=dict(re.findall(r'^(CONFIG_\w+)=(.+)$',text,re.M));values[arm]=cfg
        require(cfg.get('CONFIG_SCHED_CLASS_EXT')=='y' and cfg.get('CONFIG_DEBUG_INFO_BTF')=='y' and cfg.get('CONFIG_PROJ63_THREAD_RWLOCK_OBSERVE')=='y' and cfg.get('CONFIG_PROJ63_RWSEM_PI')=='y' and 'CONFIG_PROJ63_RWSEM_READER_PI' not in cfg and 'CONFIG_PREEMPT_RT' not in cfg and 'CONFIG_LOCK_STAT' not in cfg and 'CONFIG_PROVE_LOCKING' not in cfg,'lean target kernel',arm)
    difference={k for k in values['off'].keys()|values['on'].keys() if values['off'].get(k)!=values['on'].get(k)}
    require(difference=={'CONFIG_PROJ63_RWLOCK_PI'} and values['on']['CONFIG_PROJ63_RWLOCK_PI']=='y','single effective CONFIG difference')

def verify_inputs(root, values):
    for name, expected in values.items():
        path = frozen_file(root,name,expected)
        require(path.is_file() and digest(path.read_bytes()) == expected, 'missing or changed frozen input', name)

def read_raw(entry):
    p = entry / 'serial.txt'
    if p.is_file():
        return p.read_bytes()
    return gzip.decompress((entry / 'serial.txt.gz').read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def manifest(root):
    raw = (root / 'freeze.json').read_bytes()
    require(digest(raw) == (root / 'freeze.sha256').read_text().strip(), 'freeze digest')
    return json.loads(raw)


def online(s, prefix, ident):
    lines = s.splitlines()
    def one(test):
        indices = [i for i, line in enumerate(lines) if test(line)]
        require(len(indices) == 1, ident, 'nonunique SCX lifecycle marker', indices)
        return indices[0]
    received = one(lambda x: 'sched_ext: BPF scheduler "lockcoop" enabled' in x)
    first = one(lambda x: x.startswith(prefix+'_ATTACH id='+ident+' ') and 'state=enabled ops=lockcoop' in x)
    last = one(lambda x: x.startswith(prefix+'_AFTER id='+ident+' state=enabled ops=lockcoop'))
    stop = one(lambda x: 'sched_ext: BPF scheduler "lockcoop" disabled (' in x)
    clean = one(lambda x: 'EXIT: unregistered from user space' in x)
    process = one(lambda x: x.startswith(prefix+'_EXIT id='+ident+' ok=1 rc=0 state=disabled'))
    require(received < first < last < stop < clean < process, ident, 'premature SCX exit')
    require('(unregistered from user space)' in lines[stop] and 'runnable task stall' not in s, ident, 'involuntary stop')


def records(lines, tag):
    result = []
    for line in lines:
        m = re.match(r'^(?:\[\s*[0-9.]+\]\s*)?'+tag+r'\s+(.+)$', line)
        if not m:
            continue
        data = {}
        for field in m[1].split():
            k,v = field.split('=',1)
            require(k not in data, 'duplicate field', k)
            if k in ('lock','sem','backend'): v = int(v,16)
            elif re.fullmatch(r'-?\d+',v): v = int(v)
            data[k] = v
        result.append(data)
    return result


def one(items, label):
    require(len(items)==1,label,len(items))
    return items[0]


def functional(root):
    fr = manifest(root)
    boots = sorted(p.parent for p in root.glob('*/boot.json'))
    require(len(boots)==8 and len(fr['plan'])==8 and {tuple(v) for v in fr['plan']}==set(itertools.product(('off','on'),('off','on','trace','both'))),'functional design')
    hashes=set()
    for p,(arm,mode) in zip(boots,fr['plan']):
        b=json.loads((p/'boot.json').read_text());raw=read_raw(p);s=raw.decode();lines=s.splitlines()
        ident=fr['run_id']+'-'+p.name
        require(b['exit']==0 and b['id']==ident and b['mode']==mode and b['serial_sha']==digest(raw) and b['kernel_sha']==fr['images'][arm]['sha'] and b['initrd_sha']==fr['initrd_sha'] and digest(raw) not in hashes,p.name,'manifest')
        hashes.add(digest(raw));online(s,'STAGE4',ident);check_vm(b,s,False)
        totals=records(lines,'THREAD_RWLOCK_PI_TOTAL')
        require(len(totals)==int(mode!='off') and all(t['lost']==t['failed']==0 for t in totals),p.name,'typed observer counters')
        pi=arm=='on';trace=mode in ('trace','both')
        tr=records(lines,'P63T_FIFO');reads=one(records(lines,'P63T_SHARED'),'shared');irq=one(records(lines,'P63T_IRQ'),'raw')
        events=records(lines,'THREAD_RWLOCK_PI');actions=records(lines,'P63T_ACTION');pending=records(lines,'P63T_WAITER')
        require(len(tr)==6 and len(actions)==4 and len(pending)==24 and bool(events)==trace,p.name,'fixture inventory')
        require([irq[k] for k in ('hard','disabled','hard_try','soft','soft_try','value')]==[1,1,0,1,0,68] and not any(q['lock']==irq['lock'] for q in events),p.name,'IRQ scope')
        require(reads['R0']!=reads['R1'] and reads['e0']==reads['e1']==120 and reads['req']<=reads['both']<reads['one'] and reads['entered']==1,p.name,'shared drain')
        require(not any(q['kind'] in (2,8) and q['owner'] in (reads['R0'], reads['R1']) for q in events),p.name,'anonymous reader grant')
        if trace:
            progs=records(lines,'THREAD_RWLOCK_PI_PROG')
            tick=one([x for x in progs if x['name']=='lockcoop_tick'],'original tick program')
            require(len({(u['waits_id'],u['holds_id']) for u in progs})==1 and (not pi or tick['uses_holds']==1),p.name,'decision uses recorded maps')
        if pi and trace:
            require(any(q['kind']==12 and q['owner']==0 and q['waiter']==reads['H'] and q['lock']==reads['lock'] and q['backend']==reads['backend'] for q in events),p.name,'anonymous drain evidence')
        raw_offsets=set()
        for i,w in enumerate(tr):
            raw_offsets.add(w['backend']-w['lock'])
            require(w['trial']==i and w['read']==i%2 and w['pi']==int(pi) and w['before']==w['base']==w['after']==120 and w['eff']==(19 if pi else 120) and w['class']==(3 if pi else 2),p.name,'effective class')
            require(w['held']<=w['req']<=w['witness']<=w['unlock']<=w['rel'] and w['unlock']<=w['acq'],p.name,'typed timeline')
            if not trace:continue
            edges=[q for q in events if (q['lock'],q['backend'],q['owner'],q['waiter'])==(w['lock'],w['backend'],w['L'],w['H'])]
            begin=one([q for q in edges if q['kind']==(1 if pi else 13)],'wait or spin')
            require(begin['mode']==(2 if w['read'] else 3) and begin['role']==1 and begin['result']==((10 if w['read'] else 8) if pi else (3 if w['read'] else 5)),w,'write vs read physical contention')
            end=one([q for q in edges if q['kind']==5],'public return')
            require(w['req']<=begin['ns']<=w['witness']<=end['ns']<=w['acq'] and end['after']==(0 if w['read'] else w['H']),w,'public/wait ownership')
            require(any(q['kind']==4 and q['result']==0 and begin['ns']<=q['ns']<=end['ns'] for q in edges),w,'physical end')
            if pi:
                donate=one([q for q in edges if q['kind']==2],'donation')
                restore=one([q for q in edges if q['kind']==3],'restoration')
                require((donate['donor'],donate['before'],donate['after'],restore['donor'],restore['before'],restore['after'])==(w['H'],120,19,0,19,120),w,'true donor')
                require(begin['ns']<=donate['ns']<=w['witness']<=w['unlock']<=restore['ns'] and not any(q['kind']==8 and q['owner']==w['L'] and donate['ns']<=q['ns']<=restore['ns'] for q in events),w,'double benefit')
            else:
                require(not any(q['kind'] in (2,3) for q in edges),w,'spin/PI separation')
        require(len(raw_offsets)==1, 'same compiled layout')
        offset=next(iter(raw_offsets));counts=[]
        for a in actions:
            workers=[w for w in pending if w['trial']==a['trial']]
            require(len(workers)==len({w['tid'] for w in workers})==6,'six callers')
            require(all(w['class']==2 and w['prio']==120 and w['req']<=w['acq']<=w['rel'] and a['work_end']<=w['acq'] for w in workers) and a['class']==a['end_class']==2,'EXT class')
            require(a['backend']==a['lock']+offset,a,'actual compiled action layout')
            same=[q for q in events if (q['lock'],q['backend'],q['owner'])==(a['lock'],a['backend'],a['owner'])]
            slices=[q for q in same if q['kind']==8 and a['held']<=q['ns']<=a['work_end']]
            overlap=0
            for q in slices:
                require(pi and q['site']==4 and q['after']-q['before']==500000 and q['result']==120,'wrong real slice',q)
                concrete=0
                for w in workers:
                    if not w['req']<=q['ns']<w['acq']:continue
                    edges=[e for e in same if e['waiter']==w['tid']]
                    concrete+=int(any(e['kind']==1 and e['ns']<=q['ns'] for e in edges) and any(e['kind']==4 and e['result']==0 and q['ns']<=e['ns']<=w['acq'] for e in edges))
                overlap+=int(concrete>=4)
            if trace:require(bool(slices)==pi,'missing positive/false native',a)
            counts.append((len(slices),overlap,sorted({q['site'] for q in slices})))
        if mode=='both':
            ordinary=records(lines,'RWSEM_PI');keys={q['lock'] for q in tr+actions+[reads]}
            require(not any(q['kind'] in (1,2,5,8) and q['sem'] in keys for q in ordinary) and len(records(lines,'P63RW_FIFO'))==8 and sum(q['kind']==2 for q in ordinary)>=8,p.name,'nested double-accounting or missing ordinary arm')
        print(p.name,'all online','public PI pairs',int(pi and trace)*6,'real slices / four observed waiting / sites',counts)


def latency(root, out, expect_blocks, lock_metrics_only=False):
    fr=manifest(root)
    orders={tuple(q['arm'] for q in fr['plan'] if q['block']==i) for i in range(1,expect_blocks+1)}
    require(fr['blocks']==expect_blocks and len(fr['plan'])==3*expect_blocks and (expect_blocks==1 or orders==set(itertools.permutations(('native','off','on')))),'block design')
    require(fr['images']['native']['kernel']==fr['images']['off']['kernel']!=fr['images']['on']['kernel'],'kernel controls')
    m={};writers=[];hashes=set();service=[];active=[]
    verify_inputs(root,fr['inputs']);kernel_configs(root,fr)
    for q in fr['plan']:
        p=root/q['stem'];b=json.loads((p/'boot.json').read_text());raw=read_raw(p);s=raw.decode();arm=q['arm'];ident=fr['id']+'-'+q['stem']
        require(b['id']==ident and b['exit']==0 and b['arm']==arm and b['kernel']==fr['images'][arm]['kernel'] and b['initrd']==fr['inputs']['initrd'] and b['serial']==digest(raw) and digest(raw) not in hashes,q,'boot')
        hashes.add(digest(raw));online(s,'P63RL',ident);check_vm(b,s,True)
        data,ww=base.inspect(SimpleNamespace(read_text=lambda **_:s),q['stem'],arm,ident,q['block'])
        rows=re.findall(r'\bP63AP (L|LR) (.+)',s);lr={};writ={}
        for label,text in rows:
            v=list(map(int,text.split()))
            if label=='LR':lr[v[0],v[1]]=v
            else:writ[v[0]]=v
        split=Counter()
        for i,w in writ.items():
            r0,r1=lr[i,0],lr[i,1]
            require((r0[6],r1[6])==(89,84),'reader effective priorities',q,i)
            split['before' if w[7]<r0[4] else 'during' if w[7]<r0[5] else 'after']+=1
        require(sum(split.values())==1024,q,'M windows')
        data.update({'mid_'+k:split[k] for k in ('before','during','after')});m[q['block'],arm]=data;writers+=ww
        for scenario in base.FAIR:
            a=[r for r in ww if r['case']==scenario]
            n=[r['grants'] for r in a];require(len(n)==3 and sum(n)>0,'writer service')
            service.append(dict(stem=q['stem'],arm=arm,case=scenario,jain=sum(n)**2/(3*sum(x*x for x in n)),min_grants=min(n),zero_writers=n.count(0),zero_readers=sum(a[0][k]==0 for k in ('r0_read_grants','r1_read_grants')),max_clipped_wait_ns=max(r['max_observed_wait_ns'] for r in a)))
        tot=one(records(s.splitlines(),'THREAD_RWLOCK_PI_TOTAL'),'observer')
        require(arm!='native' or not any(tot.values()),q,'direct raw entered typed observer')
        zero_faults=tot['failed']==tot['lost']==0
        if not zero_faults:
            print('adapter observation incomplete', q['stem'],tot)
            require(lock_metrics_only,q,tot)
        data['adapter_valid']=int(zero_faults)
        active.append(dict(stem=q['stem'],arm=arm,**tot))
    complete=[i for i in range(1,expect_blocks+1) if all(m[i,arm]['adapter_valid'] for arm in ('native','off','on'))]
    print('zero-fault complete blocks',complete)
    out.mkdir(exist_ok=False);base.summarize(list(m.values()),writers,out);base.write_rows(out/'jain.csv',service);base.write_rows(out/'observer.csv',active)
    for arm in ['native','off','on']:
        b=[v for (i,a),v in m.items() if a==arm]
        print(arm,'per-boot median', {k:statistics.median(v[k] for v in b) for k in ['solo_read_ops_s','solo_write_ops_s','writer_p99_ns','writer_max_ns','mid_before','mid_during','mid_after']})
    for before,after in (('native','off'),('off','on'),('native','on')):
        for key in ('solo_read_ops_s','solo_write_ops_s','writer_p99_ns','writer_max_ns'):
            changes=[100*(m[i,after][key]/m[i,before][key]-1) for i in range(1,expect_blocks+1)]
            print(before,after,key,round(statistics.median(changes),3),sum(n>0 for n in changes),sum(n<0 for n in changes))
            if len(complete)!=expect_blocks and complete:
                sub=[100*(m[i,after][key]/m[i,before][key]-1) for i in complete]
                print('zero-fault block sensitivity',before,after,key,round(statistics.median(sub),3),sum(n>0 for n in sub),sum(n<0 for n in sub))


def ablation(root, reference):
    """Recompute the two prespecified solo-throughput contrasts from raw batch clocks."""
    fr=manifest(root)
    ref=manifest(reference)
    require(fr['base']==digest((reference/'freeze.json').read_bytes()) and fr['images']==ref['images'],'registered reference')
    require(fr['endpoints']==['solo read','solo write'] and fr['blocks']==2 and len(fr['plan'])==12,'registered endpoints and cold boots')
    seq=[[ (q['arm'],q['observer']) for q in fr['plan'] if q['block']==b ] for b in (1,2)]
    require(seq[0]==seq[1][::-1] and set(seq[0])==set(itertools.product(('native','off','on'),('off','on'))),'counterbalanced runtime toggles')
    verify_inputs(root,fr['inputs']);kernel_configs(root,fr)
    hashes=set();vals={}
    for q in fr['plan']:
        stem=q['stem'];p=root/stem;arm=q['arm'];probe=q['observer'];block=q['block'];ident=fr['id']+'-'+stem
        raw=read_raw(p);s=raw.decode();b=json.loads((p/'boot.json').read_text())
        require(b['id']==ident and b['exit']==0 and b['arm']==arm and b['observer']==probe and b['kernel']==fr['images'][arm]['kernel'] and b['initrd']==fr['inputs']['initrd'] and b['serial']==digest(raw) and digest(raw) not in hashes,stem,'raw identity')
        hashes.add(digest(raw));online(s,'P63RL',ident);check_vm(b,s,True)
        require(s.count('P63RL_OBSERVER id='+ident+' typed_probe='+probe)==1 and b['command'][-1].endswith(' proj63.typed_probe='+probe),stem,'guest option')
        totals=records(s.splitlines(),'THREAD_RWLOCK_PI_TOTAL')
        require(len(totals)==int(probe=='on') and all(t['lost']==t['failed']==0 and (arm!='native' or not any(t.values())) for t in totals),stem,'telemetry')
        require(f'P63AP_BOOT id={ident}' in s and f'P63AP_END id={ident}' in s,stem,'work lifetime')
        batches=re.findall(r'\bP63AP S (read|write) (\d+) (\d+) (\d+) (\d+) (\d+)',s)
        require(len(batches)==32,stem,'two sets of solo batches')
        for access in ('read','write'):
            rr=[tuple(map(int,v[1:])) for v in batches if v[0]==access]
            require([v[0] for v in rr]==list(range(16)) and all(v[1]<v[2] and v[3]==2048 and v[4]==1974565888 for v in rr),stem,'fixed solo work',access)
            vals[block,arm,probe,access]=32768e9/sum(v[2]-v[1] for v in rr)
    pairs=[('native','off','off','off'),('off','off','on','off')]+[(a,'off',a,'on') for a in ('native','off','on')]
    for a,p,z,o in pairs:
        for access in ('read','write'):
            print('ablation',a,p,z,o,access,[round(100*(vals[i,z,o,access]/vals[i,a,p,access]-1),3) for i in (1,2)])


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest='suite',required=True)
    a=sub.add_parser('functional');a.add_argument('inputs',type=Path)
    a=sub.add_parser('latency');a.add_argument('inputs',type=Path);a.add_argument('new_output',type=Path);a.add_argument('--blocks',type=int,choices=(1,6),default=6)
    a.add_argument('--lock-metrics-only',action='store_true',help='retain all validated API durations, disclose incomplete adapter counts, and report a complete-block sensitivity')
    a=sub.add_parser('ablation');a.add_argument('inputs',type=Path);a.add_argument('formal_reference',type=Path)
    a=ap.parse_args()
    if a.suite=='functional':functional(a.inputs)
    elif a.suite=='latency':latency(a.inputs,a.new_output,a.blocks,a.lock_metrics_only)
    else:ablation(a.inputs,a.formal_reference)
