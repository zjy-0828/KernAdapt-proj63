#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline independent check of first01 on the original machine. AI-assisted."""
import csv
from collections import Counter, defaultdict
from difflib import unified_diff
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path
import re
from statistics import median
import struct
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = ROOT / 'first01'
LOG = ROOT / 'logs/xtra02'
REF = ROOT / 'press03-R'
T = ROOT / 'repo/tests/proj63/stage3-lab/first'
SHA = {}
FIXED = ((1,8192,8192),(0,8192,8192),(2,8192,8192),(2,16384,2048),(2,2048,16384))
PLAN = {'trace':['Rd','Pd','Pd','Rd','Rd','Pd'],'policy':['P']*12}
MODE = [3]*6+[2]*6
IMAGES = {'Rd':'a93d5d3196f0bbb50ed0239907ccb11c684d93bc55c42e85c5c531cec2de05f6',
          'Pd':'d10e257bd31728df2df96e465f8b069ae85a94ae01691d632bb57046bc790001',
          'P':'3096bbbe9fdc81cb97f22fa5ae3c78862b078b17a78169d1344aa26cbe8e14eb'}
def check(c,why):
    if not c:
        raise ValueError(str(why))
def sha(x):
    return hashlib.sha256(x).hexdigest()
def load(p):
    key=str(p.resolve().relative_to(ROOT))
    b=p.read_bytes()
    SHA[key]=sha(b)
    return b
def js(path):
    return json.loads(load(path))
def verify(p):
    for row in load(p).decode().splitlines():
        h,f=row.split(maxsplit=1)
        check(sha(load(p.parent/f))==h, f)
def savecsv(name,rows):
    with (HERE/name).open('w',newline='') as fp:
        w=csv.DictWriter(fp,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
def ident():
    verify(D/'frozen.sha256')
    info={}
    for arm in IMAGES:
        p=D/arm
        verify(p/'files.sha256')
        image=load(p/'bzImage')
        check(sha(image)==IMAGES[arm],arm)
        n,size=struct.unpack_from('<II',image,0x248)
        off=((image[0x1f1] or 4)+1)*512+n
        elf=zlib.decompress(image[off:off+size],31)
        check(elf.count(b'IKCFG_ST')==elf.count(b'IKCFG_ED')==1,arm)
        config=gzip.decompress(elf.split(b'IKCFG_ST')[1].split(b'IKCFG_ED')[0])
        check(config==load(p/'.config')==load(REF/'.config')==load(p/'embedded.config'),arm)
        check(not load(p/'worktree'),arm)
        for f in ('rtmutex.c','Makefile'):
            check(load(p/f)==load(REF/f),f)
        diff=''
        for f in ('rwsem.c','rwbase_rt.c','ka3_pressure.c'):
            a,b=load(REF/f),load(p/f)
            check(b==load(D/'spec'/arm/f),f)
            tag='kernel/locking/'+f
            diff+=''.join(unified_diff(a.decode().splitlines(True),b.decode().splitlines(True),'a/'+tag,'b/'+tag))
        check(diff.encode()==load(D/'spec'/arm/'arm.patch'),arm)
        if arm=='P':
            check(diff.encode()==load(T/'policy.patch'),arm)
        info[arm]=dict(image=sha(image),config=sha(config),checkout=load(p/'checkout').decode().strip(),delta=sha(diff.encode()))
    # Instrumentation outside the policy delta must coincide.
    for f in ('rwbase_rt.c','ka3_pressure.c'):
        check(load(D/'Pd'/f)==load(D/'Rd'/f),f)
    def diff_lines(a,b):
        return [x for x in unified_diff(load(a/'rwsem.c').decode().splitlines(),
                       load(b/'rwsem.c').decode().splitlines()) if x.startswith(('+','-'))]
    check(diff_lines(REF,D/'P')==diff_lines(D/'Rd',D/'Pd'),'Pd-only drift')
    return info

def identity(p,arm,mode):
    i,e,m=[js(p/f) for f in ('identity.json','result.json','monotonic.json')]
    check(not i['ok'] and e['ok'] and e['exit']==0 and e['end']>e['start'] and
          all(i[k]==e[k] for k in i if k!='ok') and not load(p/'stderr.log'),p)
    check(m['clock']=='CLOCK_MONOTONIC' and m['boot']==e['boot'] and m['start']<m['end'],p)
    check(e['kernel']==IMAGES[arm] and e['initrd']==sha(load(ROOT/'busy.cpio')) and e['cpus']==6,p)
    cmd=i['cmd']
    for flag,expected in {'-machine':'pc,accel=kvm','-cpu':'host','-smp':'6','-kernel':str(D/arm/'bzImage'),
             '-initrd':str(ROOT/'busy.cpio'),'-append':'console=ttyS0,115200 loglevel=7 panic=-1 nokaslr ka_pressure='+str(mode)}.items():
        check(cmd.count(flag)==1 and cmd[cmd.index(flag)+1]==expected,p)
    q=[json.loads(x) for x in load(p/'qmp.jsonl').splitlines()]
    check([x['execute'] for x in q if 'execute' in x]==['qmp_capabilities','query-status',
             'query-kvm','query-cpus-fast','cont','quit'],p)
    ans={x['id']:x['return'] for x in q if 'return' in x}
    check(set(ans)==set(range(1,7)) and ans[3]['enabled'] and not ans[2]['running'],p)
    events=[x for x in q if 'event' in x]
    check([x['event'] for x in events]==['RESUME','SHUTDOWN'] and events[-1]['data']['reason']=='host-qmp-quit',p)
    start,end=[x['timestamp']['seconds']*10**9+x['timestamp']['microseconds']*1000 for x in events]
    a,b=[js(p/f'schedstat.{z}.json') for z in ('before','after')]
    pins={str(v['thread-id']):2*(v['cpu-index']+1) for v in ans[4]}
    check(sorted(pins.values())==[2,4,6,8,10,12] and set(pins)<set(a)==set(b) and len(a)==7,p)
    for tid in a:
        cpu=pins.get(tid,0)
        check(a[tid]['affinity']==b[tid]['affinity']==[cpu] and a[tid]['cpu']==b[tid]['cpu']==cpu,p)
        check(int(a[tid]['schedstat'].split()[0])<int(b[tid]['schedstat'].split()[0]),p)
    return dict(boot=p.name,variant=arm,mode=mode,host=e['boot'],kernel=e['kernel'],bios=e['bios'],qemu=e['qemu'],
                mono_start=m['start'],mono_end=m['end'],qmp_resume_offset_ns=start-e['start'],
                qmp_span_ns=end-start,qmp_end_offset_ns=e['end']-end,wall_ns=e['end']-e['start'],qmp_ordered=e['start']<=start<end<=e['end'])

@lru_cache(None)
def work(x,n):
    for _ in range(n):
        x=(x*1664525+1013904223)&0xffffffff
    return x
def workload(x,n,count,stride=1):
    a=work(x,n)
    return (count*a+count*(count-1)//2*(work(x+stride,n)-a))&0xffffffff

def fixed(p,meta,k,header,rows):
    m,x,y=FIXED[k]
    check(header==[k,m,x,y,workload(-16,x,1032,2),workload(-15,y,1032,2),
                    workload(-8,64,1032)]+[workload(-8,48000,1032)]*m+[0]*(2-m),p)
    prev=both=overlap=0
    samples=defaultdict(list)
    for j,row in enumerate(rows):
        case,seq,t,r,g,u,a,b,pr,c,d,qs,s0,e0,s1,e1=row
        check((case,seq)==(k,j) and t>prev and 0<=r<=g<=u and 0<=a<b<=g and 0<=c<d<=g and
              pr in (19,89) and qs in (19,84),(p,k,j))
        prev=t+max(e0,e1,u)
        both+=r<min(b,d)
        overlap+=max(a,c)<min(b,d)
        samples['H'].append(g-r)
        samples['last'].append(max(u,e0,e1))
        for idx,(s,e) in enumerate(((s0,e0),(s1,e1))):
            if idx<m:
                check(0<=s<e,(p,k,j))
                samples[f'M{idx}_start'].append(s)
                samples[f'M{idx}_finish'].append(e)
                samples[f'M{idx}_elapsed'].append(e-s)
            else:
                check(s==e==0,(p,k,j))
    check(len(rows)==1024,p)
    return dict(boot=p.name,variant=meta['variant'],mode=meta['mode'],case=k,both=both,overlap=overlap,
                H_max=max(samples['H']),**{z:sorted(v)[1013] for z,v in samples.items()})

def window(p,meta,h,rows):
    k,n,m,pace,slow,t,cut,drain=h
    check(n==[2,2,2,2,2,1,2,2,3,3,8,8][k] and m==int(k not in (0,2)) and
          pace==int(k in (2,3)) and slow==(k%2 if k>=6 else -1) and
          cut-t==(250000000 if k<4 else 2000000000) and drain>=cut and
          len(rows)==len({x[2] for x in rows})==n+3,(p,k))
    for j,row in enumerate(rows):
        test,i,pid,cpu,prio,prime,v1,v2,pending,first,r,g,u,peakreq,peakgot,seen,quant,gap,r2,g2,u2,total,boost=row
        count=v1+v2+pending
        check((test,i)==(k,j) and pid>0 and count>0 and pending==int(g>=cut) and
              t<=first<=r<cut and r<=g<=u<=drain and first<=peakreq<=r and peakreq<=peakgot<=u and
              0<=quant<=peakgot-peakreq and max(min(peakgot,cut)-peakreq,min(g,cut)-r)<=seen<=peakgot-peakreq,(p,k,j))
        if count==1:
            check(first==r==peakreq and g==peakgot and quant==g-r and not gap,p)
        if j<n:
            check((cpu,prio)==(1+j%2,30) and 0<prime<t and not(r2 or g2 or u2) and
                  total==workload(j,16384 if j==slow else 2048,v1+v2+1),p)
        else:
            check((cpu,prio)==(j-n+3,60-10*(j-n) if m else 50) and not prime and
                  drain<=r2<=g2<=u2 and (not pace or count==1 or gap>=200000) and
                  total==workload(j-n,512,count),p)
    check(rows[-1][20]<=rows[-2][18] and rows[-2][20]<=rows[-3][18],p)
    services=[v[6]+v[7] for v in rows]
    return dict(boot=p.name,variant=meta['variant'],mode=meta['mode'],case=k,readers=n,reader_zero=services[:-3].count(0),
                W2=services[-1],first_half=v1,second_half=v2,pending=pending,full_ns=peakgot-peakreq,
                observed_ns=seen,W2_p99=quant,peak_first=int(first==peakreq),reacquire_ns=g2-r2,
                after_cut_ns=g-cut if pending else None,W0=services[-3],W0_p99=rows[-3][16],W1=services[-2],
                reader_count=sum(services[:-3]),drain_ns=drain-cut)

def trace(w,rows,flow,events):
    j,n,res,batches,give,take,expired,deferred=flow
    who=(w['boot'],j)
    check(j==w['case'] and n==w['W2']+w['pending'] and 0<=res<=n and
          batches<=give<=min(4,w['readers'])*batches and take+expired==give and
          take<=sum(sum(line[6:9]) for line in rows[:-3]),who)
    info=dict(guest=w['boot'],arm=w['variant'],window=j,requests=n,reservations=res,service=w['W2'],
              peak_ns=w['full_ns'],batches=batches,grants=give,claimed=take,expired=expired,deferred=deferred)
    first,req,got=rows[-1][9:12]
    for name,event in zip(('first','max'),events):
        case,kind,held,cold,start,a,g,end=event
        check(case==j and name==kind and held in (0,1) and cold in (0,1) and
              first<=start<=a<=g<=end<=got and end-start<=w['full_ns'] and
              (not cold or held or w['variant']=='Rd') and held<=res and 1-held<=n-res,who)
        info[name]=dict(reserved=held,cold=cold,begin_ns=start,end_ns=end,enter_ns=a-start,
                        gate_ns=g-a,drain_ns=end-g,total_ns=end-start)
    check(info['first']['total_ns']<=info['max']['total_ns'],who)
    if n==1:
        check(res==info['first']['reserved'] and first==req and info['first']==info['max'],who)
    else:
        check(info['first']['end_ns']<=req and (info['max']==info['first'] or
                 info['max']['begin_ns']>=info['first']['end_ns']),who)
    return info

def decode(p,a,mode):
    meta=identity(p,a,mode)
    serial=load(p/'serial.log')
    text=serial.decode().replace('\r','')
    meta['serial_sha256']=sha(serial)
    check(text.count('KA_PRESSURE END')==text.count('KA_GUEST_DONE')==1 and
          text.index('KA_PRESSURE END')<text.index('KA_GUEST_DONE') and
          f'ka_pressure={mode}\n' in text and not re.search(r'WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|'
          r'rcu: .*stall|lockup|messages dropped|scheduling while atomic',text,re.I),p)
    meta['clock']=re.findall(r'Switched to clocksource (\S+)',text)
    meta['alerts']=bool(re.search(r'RT throttling activated|unstable',text,re.I))
    tags=iter(m.groups() for m in re.finditer(r'(KA_PRESSURE \w+|KA23FLOW|KA23PATH)([^\n]*)\n',text))
    def read(tag,kind=False):
        typ,fields=next(tags)
        check(typ==tag,(p,tag,typ))
        return [v if kind and i==1 else int(v,16 if tag.endswith('BEGIN') and i==5 else 10)
                for i,v in enumerate(fields.split())]
    init=read('KA_PRESSURE BEGIN')
    check(init[:5]==[mode,1,1,950000,1000000] and init[5]>0,p)
    solo={}
    if mode==3:
        for op,key in enumerate(('read_ops_s','write_ops_s')):
            s=0
            for seq in range(16):
                idx,j,dt,value=read('KA_PRESSURE SOLO')
                check((idx,j)==(op,seq) and dt>0 and value==workload(0,16,2048),p)
                s+=dt
            solo[key]=32768*10**9/s
    fixeds=[]
    windows=[]
    traces=[]
    for label in (['H0','W0','W1','W2','W3'] if mode==3 else [])+['H1','H2','H3','H4']+[f'W{i}' for i in range(4,12)]:
        key=int(label[1:])
        if label[0]=='H':
            fixeds.append(fixed(p,meta,key,read('KA_PRESSURE FIX'),[read('KA_PRESSURE H') for _ in range(1024)]))
        else:
            if a!='P':
                flow=read('KA23FLOW')
                events=[read('KA23PATH',True) for _ in range(2)]
            h=read('KA_PRESSURE WINDOW')
            check(h[0]==key,p)
            rows=[read('KA_PRESSURE ROW') for _ in range(h[1]+3)]
            w=window(p,meta,h,rows)
            windows.append(w)
            if a!='P':
                traces.append(trace(w,rows,flow,events))
    check(read('KA_PRESSURE END')==[] and next(tags,None) is None,p)
    return meta,solo,fixeds,windows,traces

def verify_controller(data,images):
    # Compare only after raw replay has completed.
    counts=Counter()
    for group in PLAN:
        ref=js(LOG/(group+'.json'))
        check(ref['group']==group and ref['images']=={a:images[a]['image'] for a in set(PLAN[group])},group)
        actual=data[group]
        check(len(actual)==len(ref['runs']) and ref['trace']==[t for run in actual for t in run[-1]],group)
        for (meta,solo,fixeds,windows,traces),row in zip(actual,ref['runs']):
            check(meta['variant']==row['variant'] and row['arm']=='R' and Path(row['path']).name==meta['boot']
                  and row['serial_sha256']==meta['serial_sha256'] and row['solo']==solo,meta['boot'])
            counts['boots']+=1
            counts['trace']+=len(traces)
            check(len(fixeds)==len(row['fixed']) and len(windows)==len(row['windows']),meta['boot'])
            for f in fixeds:
                x=row['fixed'][str(f['case'])]
                check(x['requests']==1024 and f['H']==x['p99_ns'] and f['H_max']==x['max_ns'] and
                      f['last']==x['gate_to_last_measured_endpoint_p99_ns'] and f['both']==x['both_held_at_request'] and
                      f['overlap']==x['work_intersection'],f)
                for field in ('start','finish','elapsed'):
                    vals=[f[f'M{i}_{field}'] for i in range(FIXED[f['case']][0])]
                    check(vals==x[f'background_{field}_p99_ns'],f)
                counts['H']+=1024
            for w in windows:
                r=row['windows'][str(w['case'])]['roles']
                check(r['W2']['service']==w['W2'] and r['W2']['max_full_ns']==w['full_ns'] and
                      r['W2']['issued_p99_ns']==w['W2_p99'] and r['W2']['pending']==w['pending'] and
                      r['W0']['service']==w['W0'] and r['W0']['issued_p99_ns']==w['W0_p99'] and
                      r['W1']['service']==w['W1'],w)
                counts['windows']+=1
    return dict(counts)

def per_variant(runs):
    ws=[w for r in runs for w in r[3]]
    ts=[t for r in runs for t in r[4]]
    fs=[f for r in runs for f in r[2]]
    score=dict(boots=len(runs),windows=len(ws),W2_zero=sum(w['W2']==0 for w in ws),
               W2_over60=sum(w['full_ns']>60000000 for w in ws),peak=max(ws,key=lambda w:w['full_ns']),
               reader_zero=sum(w['reader_zero'] for w in ws),reader_windows=sum(w['readers'] for w in ws),
               min_halves=[min(w[k] for w in ws) for k in ['first_half','second_half']],
               pending=sum(w['pending'] for w in ws),max_reacquire=max(w['reacquire_ns'] for w in ws),
               max_tail=max(w['after_cut_ns'] or 0 for w in ws),solo={},by_case={},fixed={})
    for key in ('read_ops_s','write_ops_s'):
        vals=[r[1][key] for r in runs if r[1]]
        score['solo'][key]=[min(vals),median(vals),max(vals)]
    for i in range(12):
        vv=[w for w in ws if w['case']==i]
        case=dict(n=len(vv),W2_zero=sum(w['W2']==0 for w in vv),W2_min=min(w['W2'] for w in vv),
                  W2=median(w['W2'] for w in vv),W2_max_ns=max(w['full_ns'] for w in vv),
                  W2_pending=sum(w['pending'] for w in vv),W0_min=min(w['W0'] for w in vv),
                  W0=median(w['W0'] for w in vv),W0_p99=median(w['W0_p99'] for w in vv))
        score['by_case'][i]=case
    for i in range(5):
        vv=[f for f in fs if f['case']==i]
        score['fixed'][i]=dict(n=len(vv),**{k:median(f[k] for f in vv) for k in vv[0] if k not in
                               ('mode','case','variant','boot','both','overlap')},max_H_p99=max(f['H'] for f in vv),
                               max_last_p99=max(f['last'] for f in vv),both=sum(f['both'] for f in vv),
                               overlap=sum(f['overlap'] for f in vv))
    if ts:
        tally={k:sum(t[k] for t in ts) for k in ('requests','reservations','batches','grants','claimed','expired','deferred')}
        groups={}
        for name,rows in [('all',ts),('mixed_unpaced',[t for t in ts if t['window']==1 or t['window']>=4])]:
            groups[name]=dict(Counter(f"cold{t['first']['cold']}_held{t['first']['reserved']}_zero{int(not t['service'])}" for t in rows))
        ratios=[t['first']['gate_ns']/t['peak_ns'] for t in ts if not t['service']]
        tally.update(first=groups,gate_share_zero=[min(ratios),max(ratios)] if ratios else [],
                     max_first_ns=max(t['first']['total_ns'] for t in ts))
        score['trace']=tally
    return score

def historic():
    """Re-read old serials to give unpaired context only."""
    old={}
    for a in ('N','W','R'):
        records=[]
        for p in sorted((ROOT/'team5/press03').glob('*-'+a)):
            s=load(p/'serial.log').decode().replace('\r','')
            modes=re.findall(r'KA_PRESSURE BEGIN (\d+) ',s)
            check(modes in (['2'],['3']),p)
            mode=int(modes[0])
            fs=[]
            ws=[]
            solo={}
            if mode==3:
                dt=[list(map(int,x.split())) for x in re.findall(r'KA_PRESSURE SOLO (.+)',s)]
                check(len(dt)==32 and [(z[0],z[1]) for z in dt]==[(op,k) for op in (0,1) for k in range(16)],p)
                for op,key in enumerate(('read_ops_s','write_ops_s')):
                    solo[key]=32768*10**9/sum(z[2] for z in dt if z[0]==op)
                h=[list(map(int,x.split())) for x in re.findall(r'KA_PRESSURE FIX (0 .+)',s)]
                v=[list(map(int,x.split())) for x in re.findall(r'KA_PRESSURE H (0 .+)',s)]
                check(len(h)==1,p)
                fs.append(fixed(p,dict(variant=a,mode=mode),0,h[0],v))
            for k in ([1,4] if mode==3 else [4]):
                h=[list(map(int,x.split())) for x in re.findall(fr'KA_PRESSURE WINDOW ({k} .+)',s)]
                rows=[list(map(int,x.split())) for x in re.findall(fr'KA_PRESSURE ROW ({k} .+)',s)]
                check(len(h)==1,p)
                ws.append(window(p,dict(variant=a,mode=mode),h[0],rows))
            records.append(dict(boot=p.name,mode=mode,solo=solo,H0=fs,windows=ws))
        check([f['mode'] for f in records]==[3]*6+([2]*6 if a=='R' else []),a)
        old[a]=records
    return old

def main():
    images=ident()
    data={}
    allruns=[]
    previous=-1
    for group,order in PLAN.items():
        pre,post=[js(LOG/f'{group}-{x}.json') for x in ('before','after')]
        host=sha((pre['boot']+'\n').encode())
        check(post['boot']==pre['boot'] and pre['monotonic_ns']>previous,group)
        previous=pre['monotonic_ns']
        labels=[f'{i+1:02}-{a}' for i,a in enumerate(order)]
        check(sorted(x.name for x in (D/group).iterdir() if x.is_dir())==labels,group)
        rows=[]
        for label,a,mode in zip(labels,order,MODE):
            result=decode(D/group/label,a,mode)
            meta=result[0]
            check(meta['host']==host and previous<meta['mono_start']<meta['mono_end']<post['monotonic_ns'],label)
            previous=meta['mono_end']
            rows.append(result)
        data[group]=rows
        allruns.extend(rows)
    for key in ('bios','qemu','host'):
        check(len({r[0][key] for r in allruns})==1,key)
    check(len({r[0]['serial_sha256'] for r in allruns})==18,'duplicate serial')
    counts=verify_controller(data,images)
    summary={a:per_variant([r for r in allruns if r[0]['variant']==a]) for a in IMAGES}
    savecsv('windows.csv',[w for r in allruns for w in r[3]])
    savecsv('clocks.csv',[r[0] for r in allruns])
    traces=[t for r in allruns for t in r[4]]
    savecsv('trace.csv',[{**{k:v for k,v in t.items() if k not in ('first','max')},
                          **{f'{kind}_{k}':v for kind in ('first','max') for k,v in t[kind].items()}} for t in traces])
    body=dict(images=images,checks=counts,summary=summary,fixed=[f for r in allruns for f in r[2]],
              solo={r[0]['boot']:r[1] for r in allruns if r[1]},unpaired_press03=historic(),inputs=SHA)
    (HERE/'cold.json').write_text(json.dumps(body,indent=2)+'\n')
    print(counts)
    print('qmp ordered',sum(r[0]['qmp_ordered'] for r in allruns),'alerts',sum(r[0]['alerts'] for r in allruns))

if __name__=='__main__':
    main()
