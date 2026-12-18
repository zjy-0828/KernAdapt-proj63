#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Second implementation. Standard library only. No collection or stats imports.

Read u64 little-endian offsets directly from sample, request, and read_sample
in same_lock.c, stream.c and readers.c. Cross-check all timing cells, clocks,
the primary costs, the balanced assignment, pairs and exported gate decisions.
This reviewer does not execute guest commands or trust system paths in logs.
"""
import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import re
import statistics
import struct
from itertools import product
from collections import defaultdict, Counter


def ok(test, msg):
    if not test:
        raise ValueError(msg)


def j(p):
    return json.loads(p.read_bytes())


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def clock(serial):
    expect=set(product(range(2),range(6)))
    d={key:[] for key in expect}
    hdr={}
    for line in serial.splitlines():
        if 'P63CLOCK ' in line:
            fields=params(line,'P63CLOCK')
            tag=fields['phase'],fields['cpu']
            ok(tag not in hdr and (fields['cs'],fields['hres'],fields['change'],fields['bad'])==(5,1,0,0),
               'wrong clock header')
            hdr[tag]=fields
        elif 'P63D ' in line:
            phase,cpu,at,data=line.split('P63D ')[1].split()
            g=d[int(phase),int(cpu)]
            seq=[int(v) for v in data.split(',')]
            ok(len(g)==int(at) and len(seq)==32,'probe order')
            g.extend(seq)
    ok(set(hdr)==expect and len({(x['set'],x['seq']) for x in hdr.values()})==1,'clock changed')
    for k,row in d.items():
        ok(len(row)==512 and min(row)==hdr[k]['min']>0 and max(row)==hdr[k]['max'],'probe summary')
    return max(max(row) for row in d.values())


def params(text,prefix):
    row,=[s.split(prefix+' ',1)[1] for s in text.splitlines() if prefix+' ' in s]
    return {k:int(v) for k,v in re.findall(r'(\w+)=(-?\d+)(?=\s|$)',row)}


def parse_binary(path,text):
    q=[json.loads(line) for line in (path/'qmp.jsonl').read_bytes().splitlines()]
    reply={x['id']:x['return'] for x in q if 'return' in x}
    requests=[x for x in q if 'execute' in x]
    ok([x['execute'] for x in requests[:7]]==['qmp_capabilities','query-status','query-kvm',
       'query-cpus-fast','cont','stop','query-status'] and requests[-1]['execute']=='quit','QMP')
    ok(reply[requests[2]['id']]['enabled'] and reply[requests[6]['id']]['status']=='paused','no paused KVM')
    files={x.stem:x for x in path.glob('*.bin')}
    exports=requests[7:-1]
    ok(len(files)==len(exports)==text.count('KA_DUMP '),'memory exports')
    arrays={}
    for x in exports:
        a=x['arguments']
        name=Path(a['filename']).stem
        p=files[name]
        ok(name not in arrays and x['execute']=='pmemsave' and reply[x['id']]=={},'pmemsave')
        addr,size,n,stride=re.findall('KA_DUMP '+name+r' addr=(\w+) bytes=(\d+) rows=(\d+) stride=(\d+)',text)[0]
        raw=p.read_bytes()
        ok(int(addr,16)==a['val'] and int(size)==len(raw)==a['size']==int(n)*int(stride),'export bounds')
        width={'samples':71,'readers':108,'sm':4}.get(name,29)
        ok(width*8==int(stride),'struct width')
        arrays[name]=list(struct.iter_unpack('<%dQ'%width,raw))
    return arrays


def fixed(arrays,c):
    is_reader='readers' in arrays
    (rows,)=arrays.values()
    ok(len(rows)==c['warm']+c['n'] and all(r[:2]==(i,int(i<c['warm'])) for i,r in enumerate(rows)),
       'wrong warmup boundary')
    rows=rows[c['warm']:]
    metrics=dict(samples=len(rows),requests=len(rows))
    base=90 if is_reader else 56
    for i,k in enumerate(('cpu','switches','migrations')):
        metrics[k]=sum(sum(r[base+i::3]) for r in rows)
    t=defaultdict(list)
    if not is_reader:
        metrics.update(first_same=sum(r[14]==1 for r in rows),got_same=sum(r[40]==1 for r in rows),
                       pi_up=sum(r[52] for r in rows),pi_down=sum(r[53] for r in rows),
                       L_max_gap=max(r[45] for r in rows),M_max_gap=max(r[51] for r in rows))
        metrics['same_pct']=metrics['got_same']*100/len(rows)
        indices={'wait':(39,9),'owner':(37,36),'to_switch':(13,37),'handoff':(39,37),
                 'remaining':(39,35),'hot':(41,39)}
        if c['bg']:
            indices.update(M_launch=(48,47),M_finish=(49,47))
        for k,(end,start) in indices.items():
            t[k]=[r[end]-r[start] for r in rows]
        return metrics,t
    for s in rows:
        t['wait'].append(s[8]-s[2])
        readers=(s[24:46],s[46:68],s[68:90])
        primary=s[4]
        peer=readers[1-primary]
        end=min([s[8],readers[0][3],readers[1][3]]+[v for v in peer[15:17] if v])
        t['window_ns'].append(max(0,end-s[11]))
        t['observed_gap'].append(max(0,min(end,peer[19])-max(s[11],peer[18])))
        t['overlap'].append(max(0,min(s[27],s[49])-max(s[26],s[48])))
        t['tail'].append(s[8]-max(r[3] for r in readers))
        t['post'].append(s[8]-max(r[4] for r in readers))
        for i,r in enumerate(readers[:2]):
            t[f'R{i}_compute'].append(r[7])
            t[f'R{i}_gap'].append(r[6])
            t[f'R{i}_off'].append(r[-1])
            t[f'R{i}_work_wall'].append(r[3]-r[1])
            if s[14+4*i]:
                t[f'M{i}_finish'].append(s[14+4*i]-s[12])
    metrics.update(dual=sum(s[6]==2 for s in rows),negative_post=sum(v<0 for v in t['post']),
                   M_max_gap=max(max(s[16],s[20]) for s in rows))
    return metrics,t


def continuous(arrays,c,text):
    window=params(text,'KA_WINDOW')
    start,end=window['begin'],window['end']
    ok(end-start==c['window']*10**9,'duration')
    t={}
    m={}
    seq=[]
    for name,table in arrays.items():
        role=name[-1].upper()
        if role!='M':
            seq.extend((s[8],role,s) for s in table if s[1]<end)
            t[role+'_wait']=[s[5]-s[1] for s in table if s[1]<end]
        col=1 if role=='M' else 7
        points=[start]+[x[col] for x in table if x[col]<=end]+[end]
        m[role+'_max_gap']=max(y-x for x,y in zip(points,points[1:]))
        m[role+'_done']=len(points)-2
        m[role+'_rate']=m[role+'_done']/c['window']
    seq.sort()
    ok(len({v[0] for v in seq})==len(seq),'serial reuse')
    standard=[r for _,role,r in seq if role!='H']
    t['ordinary_wait']=[r[5]-r[1] for r in standard]
    t['owner_hold']=[r[6]-r[5] for r in standard]
    following=[b[5]-b[1] for (_,i,_),(_,k,b) in zip(seq,seq[1:]) if i=='H' and k!='H']
    if following:
        t['after_H_wait']=following
    done=sum(1 for _,_,s in seq if s[7]<=end)
    same=sum(a[2][13]==b[2][12] for a,b in zip(seq,seq[1:]))
    m.update(ordinary_rate=(done-m.get('H_done',0))/c['window'],throughput=done/c['window'],
             same_pct=same*100/max(1,len(seq)-1),requests=len(seq),ordinary=len(standard),
             backlog=len(seq)-done,after_H=len(following),
             pi_up=sum(v[2][22] for v in seq),pi_down=sum(v[2][23] for v in seq))
    usage=[params(line,'KA_USAGE') for line in text.splitlines() if 'KA_USAGE ' in line]
    for k in ('cpu','switches','migrations'):
        m[k]=sum(s[k] for s in usage)
    return m,t


def boot(path,r,job):
    result=j(path/'result.json')
    ident=j(path/'identity.json')
    ok(result['ok'] and all(ident[k]==v for k,v in job.items()),'execution differed')
    ok(result['files']=={f.name:digest(f) for f in path.iterdir() if f.name!='result.json'},'file mutation')
    ok(result['files']['serial.log']==r['meta']['serial'] and ident['mode']==r['meta']['mode'],'bad serial')
    text=(path/'serial.log').read_text()
    ok('KA_DONE rc=0' in text and 'KA_CLEAN state=disabled' in text,'unclean exit')
    g=clock(text)
    ok(g==r['G'],'unstated clock')
    arrays=parse_binary(path,text)
    c=params(text,'KA_CONFIG')
    ok(c==r['params'],'wrong config')
    if 'KA_ACTION ' in text:
        for k,v in params(text,'KA_ACTION').items():
            ok(r['actions'][k]==v,'action '+k)
        if 'KA_PEER_TOTAL ' in text:
            for k,v in params(text,'KA_PEER_TOTAL').items():
                if k!='sem':
                    ok(r['actions']['peer_'+k]==v,'peer action '+k)
    if c['kind']==7:
        m,t=continuous(arrays,c,text)
    else:
        m,t=fixed(arrays,c)
    if 'readers' in arrays:
        m.update(jobs=params(text,'KA_SERVICE')['jobs'],helper_cpu=params(text,'KA_SERVICE_CPU')['runtime'])
    for key,value in m.items():
        ok(r['metrics'][key]==value,(path,key,value,r['metrics'][key]))
    ok(set(t)==set(r['cells']),'different endpoints')
    for k,arr in t.items():
        x=sorted(arr)
        n=len(x)
        result=dict(n=n,minimum=x[0],maximum=x[-1],mean=sum(x)/n,precise=x[0]>=100*(g+1))
        for q in (50,95,99):
            result['p'+str(q)]=x[math.ceil(q*n/100)-1]
        ok(result==r['cells'][k],(path,k,result,r['cells'][k]))
    return m['requests']


def read_table(root,filename):
    with (root/filename).open(encoding='utf-8',newline='') as f:
        yield from csv.DictReader(f)


def lines(root,data):
    for name,spec in data['scenes'].items():
        arms=spec['arms']
        n=len(arms)
        rows=spec['blocks']
        ok(spec['screen']==[arms,arms[::-1]] and len(rows)==12,'order')
        ok(all(Counter(r)==Counter(arms) for r in rows),'blocks')
        ok(all(Counter(col)==Counter(arms*(12//n)) for col in zip(*rows)),'positions')
        neighbors=Counter(pair for row in rows for pair in zip(row,row[1:]))
        ok(all(neighbors[a,b]==12//n for a in arms for b in arms if a!=b),'carryover balance')
        for phase in ('screen','blocks'):
            for i,row in enumerate(spec[phase],1):
                for pos,arm in enumerate(row,1):
                    key='%s/%s/%02d-%d-%s'%(name,phase,i,pos,arm)
                    yield key,name,arm,spec['jobs'][arm]


def vars_for(r):
    for name,cell in r['cells'].items():
        for k,v in cell.items():
            if k!='precise':
                yield f't.{name}.{k}',v
    for group,prefix in [('metrics','m'),('actions','a'),('meter','boot')]:
        for k,v in r[group].items():
            yield f'{prefix}.{k}',v
    yield 'boot.wall_ns',r['elapsed_ns']
    yield 'boot.G',r['G']
    yield 'boot.host_cpu_ns',r['meta']['host_cpu_ns']


def matches(txt,value):
    if value is None:
        return txt==''
    return math.isclose(float(txt),value,rel_tol=1e-12,abs_tol=1e-12)


def verify_summary(report,groups,pair_sets):
    passed={}
    for (name,arm),batch in groups.items():
        ok(len(batch)==14,'missing boot')
        for k in batch[0]['cells']:
            x=[r['cells'][k] for r in batch]
            a,b=x[0]['p50'],x[1]['p50']
            passed[name,arm,k]=int(min(a,b)>0 and abs(b-a)*20<=min(a,b)
                                   and all(q['precise'] for q in x))
    gates=list(read_table(report,'gates.csv'))
    ok(len(gates)==len(passed) and {(s['scene'],s['arm'],s['endpoint']):int(s['qualified'])
       for s in gates}==passed,'qualification drift')
    metrics={}
    for k,batch in groups.items():
        v=[dict(vars_for(r)) for r in batch[2:]]
        metrics[k]={key:[x[key] for x in v] for key in v[0]}
    arm_keys={(name,arm,key) for (name,arm),v in metrics.items() for key in v}
    for s in read_table(report,'arms.csv'):
        tag=s['scene'],s['arm']
        arm_keys.remove((*tag,s['metric']))
        vec=metrics[tag][s['metric']]
        for key,fn in (('median',statistics.median),('sum',sum),('min',min),('max',max)):
            ok(matches(s[key],fn(vec)),(tag,s['metric'],key))
    ok(not arm_keys,'incomplete arm summary')
    pairs=set()
    for n,definitions in pair_sets.items():
        for label in definitions:
            a,b=label.split('/')
            for k in metrics[n,a].keys()&metrics[n,b].keys():
                pairs.add((n,label,k))
    size=len(pairs)
    for row in read_table(report,'pairs.csv'):
        name,label,key=row['scene'],row['pair'],row['metric']
        pairs.remove((name,label,key))
        ref,new=label.split('/')
        v=[]
        for a,b in zip(metrics[name,ref][key],metrics[name,new][key]):
            kind=row['unit']
            if kind in ('delta','pp'):
                v.append(b-a)
            elif a>0 and b>=0:
                ok(kind in ('higher_pct','lower_pct'),'bad direction')
                v.append((b-a)/a*(100 if kind=='higher_pct' else -100))
        ok(len(v)==int(row['n']),'bad denominator')
        if v:
            for field,fn in (('median',statistics.median),('min',min),('max',max)):
                ok(matches(row[field],fn(v)),(name,label,key,field))
        if row['unit']!='delta':
            ok(int(row['improved'])==sum(x>0 for x in v) and int(row['worse'])==sum(x<0 for x in v)
               and int(row['equal'])==v.count(0),'bad direction count')
        if key.startswith('t.'):
            k=key.split('.')[1]
            ok(int(row['qualified'])==passed[name,ref,k]*passed[name,new,k],'bad pair gate')
    ok(not pairs,'missing pairs')
    print(len(passed),'eligibility decisions and',size,'paired summaries reproduced')


def run_review(roots,report=None,pilot=False):
    total=n=0
    groups=defaultdict(list)
    pairs={}
    seen=set()
    for root in roots:
        data=j(root/('summary.json' if pilot else 'measurements.json'))
        plan=j(root/'plan.json')
        if pilot:
            jobs=[(k,k,'pilot',v) for k,v in plan.items()]
        else:
            jobs=list(lines(root,plan))
            pairs.update({k:v['pairs'] for k,v in plan['scenes'].items()})
        ok(set(data)=={v[0] for v in jobs},'set mismatch')
        for key,name,arm,spec in jobs:
            r=data[key]
            ok(r['meta']['serial'] not in seen,'duplicate boot')
            seen.add(r['meta']['serial'])
            total+=boot(root/key,r,spec)
            n+=1
            groups[name,arm].append(r)
    print(n,'boots,',n*6144,'probes,',total,'post-warmup requests (stream counts arrivals)')
    if report:
        verify_summary(report,groups,pairs)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('roots',type=Path,nargs='+')
    p.add_argument('--report',type=Path)
    p.add_argument('--pilot',action='store_true')
    a=p.parse_args()
    run_review(a.roots,a.report,a.pilot)
