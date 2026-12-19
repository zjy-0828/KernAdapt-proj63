#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""AI-assisted, offline raw-serial audit. Never imports a launcher or a prior decoder."""
from collections import defaultdict, Counter
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from statistics import median
import csv, json, re

E=Path(__file__).resolve().parent
D=E.parent/'press03'
S=D.parent.parent
L=S/'logs/r02'
P=S/'repo/tests/proj63/stage3'
G=P.parent/'stage3-lab/first'
ORD=('NWR','WRN','RNW','NRW','RWN','WNR')
ARMS={'N':(0,0),'W':(1,0),'R':(1,1)}
IDS={'N':'10cef6980d98a56d99f348d5fb93830c1b7e9a05784f451938e36aa9ace6ba1a',
     'W':'194a1db0cc65e69ce7f51f52e269acdaa4f27d31f1e0058607fa2dd5bc74d0d2',
     'R':'a13e1a3cb2fe7f1275e30ec4defdbd80fa31626da22cdefafedab80579649680'}
FIX=[(1,8192,8192),(0,8192,8192),(2,8192,8192),(2,16384,2048),(2,2048,16384)]
NR=[2,2,2,2,2,1,2,2,3,3,8,8]
BOOK={}
def need(test,msg):
    if not test:
        raise ValueError(str(msg))
def raw(f):
    b=f.read_bytes()
    BOOK[str(f.relative_to(S))]=sha256(b).hexdigest()
    return b
def read(f):
    return json.loads(raw(f))
def wr(path,data):
    (E/path).write_text(json.dumps(data,indent=2,ensure_ascii=False)+'\n')
def sheet(name,rows):
    with (E/name).open('w',newline='') as f:
        w=csv.DictWriter(f,rows[0].keys())
        w.writeheader()
        w.writerows(rows)
def q99(samples):
    if len(samples)==1024:
        return sorted(samples)[1013]
    raise ValueError('unexpected sample count')
@lru_cache(None)
def at(x,iterations):
    for _ in range(iterations):
        x=(x*1664525+1013904223)&0xffffffff
    return x
def work(seed,steps,n,delta=1):
    start=at(seed,steps)
    inc=at(seed+delta,steps)-start
    return (start*n+inc*(n*(n-1)//2))&0xffffffff

def identity(d,arm,mode,host):
    start=read(d/'identity.json')
    end=read(d/'result.json')
    mono=read(d/'monotonic.json')
    need(not start['ok'] and end['ok'] and end['exit']==0 and
        all(end[k]==v for k,v in start.items() if k!='ok'),d)
    need(mono['clock']=='CLOCK_MONOTONIC' and mono['boot']==host==end['boot']
        and mono['start']<mono['end'] and end['start']<end['end'],d)
    need(end['kernel']==IDS[arm] and end['initrd']==INITRD and end['cpus']==6,d)
    need(not raw(d/'stderr.log') and raw(d.with_suffix('.rc')).strip()==b'0',d)
    cmd=end['cmd']
    for flag,token in {'-machine':'pc,accel=kvm','-smp':'6','-cpu':'host',
                       '-kernel':str(S/f'press03-{arm}/bzImage'),'-initrd':str(S/'busy.cpio'),
                       '-append':'console=ttyS0,115200 loglevel=7 panic=-1 nokaslr ka_pressure='+str(mode)}.items():
        need(cmd.count(flag)==1 and cmd[cmd.index(flag)+1]==token,(d,flag))
    q=[json.loads(line) for line in raw(d/'qmp.jsonl').splitlines()]
    names=[x['execute'] for x in q if 'execute' in x]
    need(names==['qmp_capabilities','query-status','query-kvm','query-cpus-fast','cont','quit'],d)
    ans={x['id']:x['return'] for x in q if 'return' in x}
    need(set(ans)==set(range(1,7)) and ans[3]['enabled'] and not ans[2]['running'],d)
    events=[x for x in q if 'event' in x]
    need([x['event'] for x in events]==['RESUME','SHUTDOWN'] and events[-1]['data']['reason']=='host-qmp-quit',d)
    resume,shutdown=[x['timestamp']['seconds']*10**9+x['timestamp']['microseconds']*1000 for x in events]
    pins={str(v['thread-id']):2*(v['cpu-index']+1) for v in ans[4]}
    a,b=[read(d/f'schedstat.{side}.json') for side in ['before','after']]
    need(sorted(pins.values())==[2,4,6,8,10,12] and set(pins)<set(a)==set(b) and len(a)==7,d)
    runnable={}
    for tid,pre in a.items():
        post=b[tid]
        cpu=pins.get(tid,0)
        need(pre['cpu']==post['cpu']==cpu and pre['affinity']==post['affinity']==[cpu],d)
        (x,y,z),(u,v,w)=[list(map(int,item['schedstat'].split())) for item in (pre,post)]
        need(u>x and v>=y and w>=z,d)
        runnable[cpu]=v-y
    return dict(boot=d.name,arm=arm,mode=mode,start=mono['start'],end=mono['end'],
                wall_minus_mono_ns=end['end']-end['start']-mono['end']+mono['start'],
                qmp_ns=shutdown-resume,qmp_ordered=end['start']<=resume<shutdown<=end['end'],
                max_host_runnable_ns=max(runnable.values()),w2_cpu_runnable_ns=runnable[12],
                qemu=end['qemu'],bios=end['bios'],cmdline=cmd[-1])

def fixed(boot,i,spec,rr):
    m,a,b=FIX[i]
    need(spec==[i,m,a,b,work(-16,a,1032,2),work(-15,b,1032,2),work(-8,64,1032)]+
         [work(-8,48000,1032)]*m+[0]*(2-m),('fixed checksum',boot,i))
    acc=defaultdict(list)
    both=overlap=p0=p1=0
    prev=-1
    for j,row in enumerate(rr):
        k,n,t,r,g,u,a0,b0,pr0,a1,b1,pr1,s0,e0,s1,e1=row
        need((k,n)==(i,j) and t>prev and 0<=r<=g<=u and 0<=a0<b0<=g and 0<=a1<b1<=g,(boot,i,j))
        need(pr0 in (19,89) and pr1 in (19,84) and (boot.endswith('R') or (pr0,pr1)==(89,84)),boot)
        p0+=pr0==19
        p1+=pr1==19
        both+=r<min(b0,b1)
        overlap+=max(a0,a1)<min(b0,b1)
        prev=t+max(u,e0,e1)
        acc['h'].append(g-r)
        acc['last'].append(max(u,e0,e1))
        acc['tail'].append(g-max(b0,b1))
        for k,(s,e) in enumerate([(s0,e0),(s1,e1)]):
            if k>=m:
                need(s==e==0,(boot,i,j))
            else:
                need(0<=s<e,(boot,i,j))
                for key,val in [('start',s),('elapsed',e-s),('finish',e)]:
                    acc['m%d_%s'%(k,key)].append(val)
    return dict(h_p99=q99(acc['h']),h_p50=sorted(acc['h'])[511],h_p95=sorted(acc['h'])[972],
                h_max=max(acc['h']),both=both,overlap=overlap,prio0=p0,prio1=p1,
                **{k+'_p99':q99(vals) for k,vals in acc.items() if k!='h'})

def window(boot,header,rr):
    k,n,m,p,slow,t,cut,drain=header
    arm=boot[-1]
    need((n,m,p,slow)==(NR[k],int(k not in (0,2)),int(k in (2,3)),(k%2 if k>=6 else -1)),boot)
    need(cut-t==(250000000 if k<4 else 2000000000) and drain>=cut and len(rr)==n+3,boot)
    need(len({v[2] for v in rr})==n+3,boot)
    for j,line in enumerate(rr):
        case,i,pid,cpu,prio,prime,h1,h2,pending,first,req,got,rel,pq,pg,seen,p99,gap,req2,got2,rel2,total,boost=line
        nserv=h1+h2
        count=nserv+pending
        need((case,i)==(k,j) and pid>0 and count>0 and pending==int(got>=cut) and
             t<=first<=req<cut and req<=got<=rel<=drain and first<=pq<=req and pq<=pg<=rel and
             0<=p99<=pg-pq and max(0,min(cut,pg)-pq,min(cut,got)-req)<=seen<=pg-pq,(boot,k,j))
        need((pq==req and pg==got) or (pq<req and pg<=req), (boot,k,j))
        if count==1:
            need(first==req==pq and got==pg and p99==pg-pq and gap==0,boot)
        if j<n:
            need((cpu,prio)==(j%2+1,30) and 0<prime<t and req2==got2==rel2==0,boot)
            need(total==work(j,16384 if j==slow else 2048,nserv+1),boot)
        else:
            need((cpu,prio)==(3+j-n,60-10*(j-n) if m else 50) and not prime and drain<=req2<=got2<=rel2,boot)
            need(total==work(j-n,512,count) and (not p or count==1 or gap>=200000),boot)
    need(rr[-1][20]<=rr[-2][18] and rr[-2][20]<=rr[-3][18],boot)
    firsts=[z[9]-t for z in rr[-3:]]
    earlier=min(firsts[:2])
    seen_first='before' if firsts[2]<earlier else 'tie' if firsts[2]==earlier else 'after'
    service=[z[6]+z[7] for z in rr]
    return dict(boot=boot,arm=arm,case=k,n=n,mode=3 if boot[3]=='B' else 2,slow=slow,
        w2_service=nserv,w2_first_half=h1,w2_second_half=h2,w2_pending=pending,first_rank=seen_first,
        w0_first_ns=firsts[0],w1_first_ns=firsts[1],w2_first_ns=firsts[2],
        peak_request_ns=pq-t,peak_grant_ns=pg-t,peak_is_first=pq==first,
        full_ns=pg-pq,visible_ns=seen,w2_p99=p99,tail_ns=cut-req if pending else 0,
        after_cut_ns=got-cut if pending else None,reacquire_ns=got2-req2,drain_ns=drain-cut,
        w0_service=service[-3],w1_service=service[-2],w0_p99=rr[-3][16],w1_p99=rr[-2][16],
        reader_service=sum(service[:-3]),reader_zero=service[:-3].count(0))

def decode(d,arm,mode,meta):
    serial=raw(d/'serial.log')
    meta['sha256']=sha256(serial).hexdigest()
    text=serial.decode().replace('\r','')
    need(text.count('KA_PRESSURE END')==text.count('KA_GUEST_DONE')==1 and
         text.index('KA_PRESSURE END')<text.index('KA_GUEST_DONE') and
         'Command line: '+meta['cmdline']+'\n' in text,d)
    need(not re.search(r'WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|\bFAIL\b|'
                  r'rcu: .*stall|messages dropped|scheduling while atomic|soft lockup|hard LOCKUP',text,re.I),d)
    meta['clock']=re.findall(r'Switched to clocksource (\S+)',text)
    meta['clock_alert']=bool(re.search(r'RT throttling activated|unstable',text,re.I))
    rows=iter(line.split('KA_PRESSURE ',1)[1].split() for line in text.splitlines() if 'KA_PRESSURE ' in line)
    def get(tag):
        typ,*fields=next(rows)
        need(typ==tag,(d,typ,tag))
        return [int(v,16 if tag=='BEGIN' and idx==5 else 10) for idx,v in enumerate(fields)]
    intro=get('BEGIN')
    need(intro[:5]==[mode,*ARMS[arm],950000,1000000] and intro[5]>0,d)
    vals={}
    if mode==3:
        for op,name in enumerate(['solo_read','solo_write']):
            durations=[]
            for j in range(16):
                tag,idx,dt,chk=get('SOLO')
                need((tag,idx)==(op,j) and dt>0 and chk==work(0,16,2048),d)
                durations.append(dt)
            vals[name]=32768*10**9/sum(durations)
            vals[name+'_slowest_to_median']=max(durations)/median(durations)
    for k in ([0,'w0','w1','w2','w3'] if mode==3 else [])+[1,2,3,4]+['w'+str(n) for n in range(4,12)]:
        if isinstance(k,int):
            f=fixed(d.name,k,get('FIX'),[get('H') for j in range(1024)])
            vals.update({'H%d_%s'%(k,key):v for key,v in f.items()})
        else:
            spec=get('WINDOW')
            need(int(k[1:])==spec[0],d)
            w=window(d.name,spec,[get('ROW') for j in range(spec[1]+3)])
            windows.append(w)
            vals.update({k+'_'+key:w[key] for key in ('w0_service','w1_service','w0_p99','w2_service','reader_service')})
    need(get('END')==[] and next(rows,None) is None,d)
    return vals

def paired():
    result={}
    groups=[{'N':{},'W':{},'R':{}} for _ in range(6)]
    for tag,row in metrics.items():
        if tag[3]=='B':
            groups[int(tag[4])-1][tag[-1]]=row
    for key in sorted(groups[0]['R']):
        if key.split('_')[-1] in ('both','overlap','prio0','prio1'):
            continue
        perarm={a:[b[a][key] for b in groups] for a in 'NWR'}
        item={a:median(v) for a,v in perarm.items()}
        for x,y in ('RW','RN','WN'):
            num,den=perarm[x],perarm[y]
            if min(den)<=0:
                item[x+y]=dict(denominator_zeros=den.count(0))
                continue
            ratios=[(a-b)*100/b for a,b in zip(num,den)]
            order=sorted(ratios)
            item[x+y]=dict(median=median(ratios),q25=order[1],q75=order[4],
                           decreased=sum(r<0 for r in ratios),min=min(ratios),max=max(ratios),block=ratios)
        result[key]=item
    return result

def summary(ws):
    z=[w for w in ws if not w['w2_service']]
    long=[w for w in ws if w['full_ns']>60000000]
    return dict(n=len(ws),zeros=len(z),pending=sum(w['w2_pending'] for w in ws),
                above_60ms=len(long),peak_first=sum(w['peak_is_first'] for w in long),
                peak_ns=max(w['full_ns'] for w in ws),service=median(w['w2_service'] for w in ws),
                max_after_cut_ns=max(w['after_cut_ns'] or 0 for w in ws),
                max_reacquire_ns=max(w['reacquire_ns'] for w in ws),reader_zeros=sum(w['reader_zero'] for w in ws),
                zero_first_rank=dict(Counter(w['first_rank'] for w in z)),
                zero_ids=[w['boot'] for w in z])

def markdown_compare(pairs,ws):
    report=raw(L/'pressure.md').decode()
    labels={'单读吞吐':'solo_read','单写吞吐':'solo_write'}
    for i in range(5):
        labels[f'H{i} 等待 P99']=f'H{i}_h_p99'
        labels[f'H{i} 至最后端点 P99']=f'H{i}_last_p99'
    for i in (1,4):
        labels[f'窗{i} 高优写者服务数']=f'w{i}_w0_service'
        labels[f'窗{i} 高优写者 P99']=f'w{i}_w0_p99'
    score=0
    for line in report.splitlines():
        if not line.startswith('| '):
            continue
        fields=[v.strip() for v in line.split('|')[1:-1]]
        if fields[0] in labels:
            label,a,mid,iqr,ext,trend=fields
            r=pairs[labels[label]][a.replace('/','')]
            expected=(f"{r['median']:+.2f}%",f"{r['q25']:+.2f}% 至 {r['q75']:+.2f}%",
                      f"{r['min']:+.2f}% 至 {r['max']:+.2f}%",f"{r['decreased']}/6")
            need(expected==(mid,iqr,ext,trend),(label,a,expected,fields))
            score+=1
        if fields[0].isdigit():
            k,arm=fields[:2]
            rows=[w for w in ws if w['arm']==arm and w['case']==int(k)]
            s=summary(rows)
            def ms(v):
                return f"{v/1e6:.6f}" if v else "—"
            expected=[str(min(r['w2_service'] for r in rows)),str(s['service']),str(s['zeros'])+'/'+str(s['n']),
                      str(s['pending']),ms(max(r['visible_ns'] for r in rows)),ms(s['peak_ns']),str(s['above_60ms']),
                      ms(s['max_after_cut_ns']),ms(s['max_reacquire_ns']),ms(median(r['w0_p99'] for r in rows)),
                      str(s['reader_zeros'])+'/'+str(sum(r['n'] for r in rows))]
            need(expected==fields[2:],(expected,fields))
            score+=1
    return score

if __name__=='__main__':
    cfg=read(D/'inputs.json')
    host=sha256(raw(D/'host-boot')).hexdigest()
    INITRD=sha256(raw(S/'busy.cpio')).hexdigest()
    need(INITRD==cfg['platform']['initrd'],INITRD)
    for a in ARMS:
        path=S/f'press03-{a}'
        inputs=cfg['arms'][a]
        need(sha256(raw(path/'bzImage')).hexdigest()==inputs['kernel']==IDS[a],a)
        for n in ('.config','rwsem.c','rwbase_rt.c','rtmutex.c','ka3_pressure.c'):
            need(sha256(raw(path/n)).hexdigest()==inputs['hashes'][n],n)
        need(raw(path/'ka3_pressure.c')==raw(P/'pressure.c'),a)
    pre,post=[read(L/f'pressure-{s}.json') for s in ['before','after']]
    need(pre['boot']==post['boot']==raw(D/'host-boot').decode().strip(),'host boot')
    desired=[(f'B{idx}',a,3) for idx,order in enumerate(ORD,1) for a in order]
    desired+=[(f'E{i}','R',2) for i in range(1,7)]
    plan=[(f'{i:02}',b,a,str(m)) for i,(b,a,m) in enumerate(desired,1)]
    need([tuple(row.split('\t')) for row in raw(D/'schedule.tsv').decode().splitlines()[1:]]==plan,'schedule')
    need(len(list(D.glob('??-??-?.rc')))==24 and len(list(D.glob('*/result.json')))==24,'records')
    boots=[]; metrics={}; windows=[]
    mono=pre['monotonic_ns']
    for i,b,a,m in plan:
        path=D/f'{i}-{b}-{a}'
        meta=identity(path,a,int(m),host)
        need(meta['start']>mono and meta['end']<post['monotonic_ns'],path)
        mono=meta['end']
        metrics[path.name]=decode(path,a,int(m),meta)
        boots.append(meta)
    need(len({b['sha256'] for b in boots})==24 and len(windows)==264,'duplicate or incomplete')
    for key in ('qemu','bios'):
        need({r[key] for r in boots}=={cfg['platform'][key]},key)
    pairs=paired()
    match=markdown_compare(pairs,windows)
    need(match==84,'published tables')
    armwindows={a:{k:summary([w for w in windows if w['arm']==a and w['case']==k]) for k in range(12)} for a in ARMS}
    extras={f'R-{m}':{k:summary([w for w in windows if w['arm']=='R' and w['mode']==m and w['case']==k])
                          for k in range(4,12)} for m in [2,3]}
    wr('results.json',dict(pairs=pairs,arms=armwindows,extended_R=extras,per_boot=metrics,
                            audit_rows=match,raw_H=1024*sum(sum(k.endswith('_h_p99') for k in r) for r in metrics.values()),
                            window_count=len(windows),inputs=BOOK))
    sheet('windows.csv',windows)
    sheet('over60.csv',[w for w in windows if w['full_ns']>60000000])
    sheet('identity.csv',boots)
    print('matches',match,'windows',len(windows),'clocks',Counter(str(b['clock']) for b in boots))
    print('clock alerts',sum(b['clock_alert'] for b in boots),'QMP ordered',sum(b['qmp_ordered'] for b in boots))
    for key in ('wall_minus_mono_ns','max_host_runnable_ns','w2_cpu_runnable_ns'):
        v=[b[key] for b in boots]
        print(key,min(v),median(v),max(v),boots[v.index(max(v))]['boot'])
    for a in ARMS:
        print(a,summary([w for w in windows if w['arm']==a]))
    for a in extras:
        print(a,{k:extras[a][k]['zeros'] for k in extras[a]})
    for key,r in pairs.items():
        if key.startswith('H') and (key.endswith('_p99') or key=='H0_h_max') or key in ('solo_read','solo_write','w1_w0_p99','w1_w0_service','w4_w0_p99','w4_w0_service'):
            print(key,*[round(r[a],2) for a in 'NWR'],*[f"{a} {r[a]['median']:+.2f}% ({r[a]['decreased']}/6)" for a in ('RW','RN','WN')])
    for k in (0,1,2,3,4):
        for arm in 'NWR':
            print('H',k,arm, [sum(v[f'H{k}_{x}'] for tag,v in metrics.items() if tag.endswith(arm) and tag[3]=='B') for x in ('both','overlap','prio0','prio1')])
