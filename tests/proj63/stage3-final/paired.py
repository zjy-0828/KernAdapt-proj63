#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""NWRP offline replay. Business checks adapted from team5/cold/verify.py (MIT)."""
import sys
from collections import defaultdict
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from statistics import median


ROOT = Path(sys.argv[1]).resolve()
SHA = {}
FIXED = ((1,8192,8192),(0,8192,8192),(2,8192,8192),(2,16384,2048),(2,2048,16384))
ORDER = 'NWPR WRNP RPWN PNRW PNRW RPWN WRNP NWPR RP PR PR RP'.split()
KERNEL = {a: ROOT/('first01/P' if a=='P' else 'press03-'+a)/'bzImage' for a in 'NWRP'}
IMAGES = {'N':'10cef6980d98a56d99f348d5fb93830c1b7e9a05784f451938e36aa9ace6ba1a',
          'W':'194a1db0cc65e69ce7f51f52e269acdaa4f27d31f1e0058607fa2dd5bc74d0d2',
          'R':'a13e1a3cb2fe7f1275e30ec4defdbd80fa31626da22cdefafedab80579649680',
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
def identity(p,arm,mode):
    i,e,m=[js(p/f) for f in ('identity.json','result.json','monotonic.json')]
    check(not i['ok'] and e['ok'] and e['exit']==0 and e['end']>e['start'] and
          all(i[k]==e[k] for k in i if k!='ok') and not load(p/'stderr.log'),p)
    check(m['clock']=='CLOCK_MONOTONIC' and m['boot']==e['boot'] and m['start']<m['end'],p)
    check(e['kernel']==IMAGES[arm] and e['initrd']==sha(load(ROOT/'busy.cpio')) and e['cpus']==6,p)
    cmd=i['cmd']
    for flag,expected in {'-machine':'pc,accel=kvm','-cpu':'host','-smp':'6','-kernel':str(KERNEL[arm]),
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
    cpu_ns=queue_ns=slices=0
    for tid in a:
        cpu=pins.get(tid,0)
        check(a[tid]['affinity']==b[tid]['affinity']==[cpu] and a[tid]['cpu']==b[tid]['cpu']==cpu,p)
        check(int(a[tid]['schedstat'].split()[0])<int(b[tid]['schedstat'].split()[0]),p)
        x,y=[list(map(int,z[tid]['schedstat'].split())) for z in (a,b)]
        check(all(v>=u for u,v in zip(x,y)),p)
        cpu_ns+=y[0]-x[0]
        queue_ns+=y[1]-x[1]
        slices+=y[2]-x[2]
    return dict(cpu_ns=cpu_ns,queue_ns=queue_ns,slices=slices,boot=p.name,variant=arm,mode=mode,host=e['boot'],kernel=e['kernel'],bios=e['bios'],qemu=e['qemu'],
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
                H50=sorted(samples['H'])[511],H95=sorted(samples['H'])[972],H_max=max(samples['H']),**{z:sorted(v)[1013] for z,v in samples.items()})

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
                read_s=sum(services[:-3])*10**9/(cut-t),write_s=sum(services[-3:])*10**9/(cut-t),
                reader_boost_checks_positive=sum(row[-1] for row in rows[:-3]),
                writer_boost_checks_positive=sum(row[-1] for row in rows[-3:]),
                pending_all=sum(row[8] for row in rows),reader_count=sum(services[:-3]),drain_ns=drain-cut)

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
    check(init[:5]==[mode,int(a!="N"),int(a in "RP"),950000,1000000] and init[5]>0,p)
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
    for label in (['H0','W0','W1','W2','W3'] if mode==3 else [])+['H1','H2','H3','H4']+[f'W{i}' for i in range(4,12)]:
        key=int(label[1:])
        if label[0]=='H':
            fixeds.append(fixed(p,meta,key,read('KA_PRESSURE FIX'),[read('KA_PRESSURE H') for _ in range(1024)]))
        else:
            h=read('KA_PRESSURE WINDOW')
            check(h[0]==key,p)
            rows=[read('KA_PRESSURE ROW') for _ in range(h[1]+3)]
            w=window(p,meta,h,rows)
            windows.append(w)
    check(read('KA_PRESSURE END')==[] and next(tags,None) is None,p)
    return meta,solo,fixeds,windows


def summary(v):
    return dict(n=len(v),minimum=min(v),median=median(v),maximum=max(v))

def budget(ratios,low,high):
    return None not in ratios and low<=median(ratios)<=high

def gate_tests():
    check(budget([.7]*8,0,.7),'inclusive 30%')
    check(not budget([.70001]*8,0,.7),'miss 30%')
    check(budget([.8]*8,.8,float('inf')),'inclusive retention')
    check(not budget([.79999]*8,.8,float('inf')),'miss retention')
    check(budget([1.2]*12,0,1.2),'inclusive cost')
    check(not budget([1.20001]*12,0,1.2),'miss cost')
    check(not budget([None]+[1]*11,0,1.2),'zero denominator')
    check(not budget([.6]*4+[.9]*4,0,.7),'even median')

def replay():
    for a,h in IMAGES.items():
        check(sha(load(KERNEL[a]))==h,a)
    check(sha(load(ROOT/'busy.cpio'))=='4c6ab30db716b46bac6abb164e38cfb4b70c35fbd714ae872e793cb8eff86cc6','initrd')
    if sys.argv[2:]==['--test']:
        gate_tests()
        for i,a in enumerate('NWR',1):
            decode(ROOT/f'team5/press03/0{i}-B1-{a}',a,3)
        for n in (1,7):
            decode(ROOT/f'first01/policy/0{n}-P','P',3 if n==1 else 2)
        print('8 budget checks and 5 historical fixtures passed. No prospective data analyzed.')
        return
    check(len(sys.argv)==2,'usage: python3 -IB paired.py ~/ka-stage3-1220 [--test]')
    base=ROOT/'final-p/boots'
    check(sha(load(base.parent/'protocol.md'))=='404a5a197108889021e0dc20e797af4323472ea69427c20af78a3cd85e76e488','protocol')
    order=[f'{i:02}-{a}' for i,s in enumerate(ORDER,1) for a in s]
    check({p.name for p in base.iterdir() if p.is_dir()}==set(order),'unexpected or missing boot')
    boots={}
    values=defaultdict(dict)
    last=0
    for name in order:
        i=int(name[:2])
        a=name[-1]
        p=base/name
        meta,solo,h,w=decode(p,a,3 if i<=8 else 2)
        check(last<meta['mono_start'],name)
        last=meta['mono_end']
        check(meta['clock']==['kvm-clock'] and not meta['alerts'],name)
        cmd=js(p/'result.json')['cmd']
        norm=cmd[:]
        for flag in ('-kernel','-append'):
            norm[norm.index(flag)+1]=''
        if not boots:
            reference=norm
        check(norm==reference,name)
        boots[name]=dict(meta=meta,solo=solo,fixed=h,windows=w)
        v=values[a][i]=dict(solo)
        for field in ('cpu_ns','queue_ns','slices'):
            v[field]=meta[field]
        for label,rows in [('H',h),('win',w)]:
            for r in rows:
                for key,x in r.items():
                    if key not in ('case','mode','boot','variant') and x is not None:
                        v[f"{label}{r['case']}.{key}"]=x
    for key,n in [('host',1),('bios',1),('qemu',1),('serial_sha256',40)]:
        check(len({b['meta'][key] for b in boots.values()})==n,key)
    stats={}
    pairs={}
    for label,indices in [('all',range(1,13)),('mode3',range(1,9)),('mode2',range(9,13))]:
        stats[label]={}
        pairs[label]={}
        for a,blocks in values.items():
            seen=defaultdict(list)
            for i in indices:
                for k,x in blocks.get(i,{}).items():
                    seen[k].append(x)
            stats[label][a]={k:summary(x) for k,x in seen.items()}
        for ab in ('PN','PW','PR','RN','RW','WN'):
            x,y=(values[a] for a in ab)
            out=pairs[label][ab]={}
            for k in stats[label][ab[0]]:
                ids=[i for i in indices if i in y and k in y[i] and i in x and k in x[i]]
                if not ids:
                    continue
                ratios=[x[i][k]/y[i][k] if y[i][k] else None for i in ids]
                out[k]=dict(blocks=ids,ratios=ratios,median=None if None in ratios else median(ratios))
    fairness={}
    zero={}
    for a in values:
        cases=[w for name,b in boots.items() if name.endswith(a) for w in b['windows']]
        zero[a]=sorted(set(w['boot'] for w in cases if not w['W2']))
        for j in range(12):
            ww=[w for w in cases if w['case']==j]
            fairness[f'{a}{j}']=dict(n=len(ww),zero=sum(not w['W2'] for w in ww),
                peak=max(w['full_ns'] for w in ww),over60=sum(w['full_ns']>60000000 for w in ww),
                pending=sum(w['pending'] for w in ww),reader_zero=sum(w['reader_zero'] for w in ww),
                completed_after_cut=sum(w['after_cut_ns'] is not None for w in ww))
    pp=[fairness[f'P{j}'] for j in range(12)]
    gates=dict(P_service=not zero['P'],R_repeat=len(zero['R'])>=2,
               P_peak=not any(w['over60'] for w in pp),readers=not any(w['reader_zero'] for w in pp))
    for ab,keys,low,high in [
        ('PN',['H0.H'],0,.7),('PW',['H0.H'],0,.7),
        ('PR',['H0.M0_finish','H0.last','win1.W0_p99','win4.W0_p99'],0,1.2),
        ('PR',['win1.W0','win4.W0','read_ops_s','write_ops_s'],.8,float('inf'))]:
        for key in keys:
            r=pairs['all'][ab][key]
            check(len(r['blocks'])==(12 if key.startswith('win4.') else 8),key)
            gates[ab+' '+key]=budget(r['ratios'],low,high)
    print(json.dumps(dict(boots=boots,paired=pairs,stats=stats,fairness=fairness,zero_boots=zero,
        wall_flags=[n for n,b in boots.items() if not b['meta']['qmp_ordered']],
        engineering_gates=gates,engineering_pass=all(gates.values()),formal_timing=False,
        inputs=SHA),indent=2,allow_nan=False))

if __name__=='__main__':
    replay()
