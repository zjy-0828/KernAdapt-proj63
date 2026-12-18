#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent replay of time windows, including the backlog at the boundary."""
from collections import Counter, defaultdict
from pathlib import Path
import sys
from actions import config, trace
from raw import load, records, single, require, decode, ordered

REQUEST = """planned request slept owner sw got finish done serial prev_cpu sleep_cpu sw_cpu cpu end_cpu
cls end_cls prio end_prio fast sum work gap pi_up pi_down sleeps sw_class
runtime switches migrations""".split()


def work(n):
    # Exact affine congruence by squaring, including wraparound.
    a,b,x=1664525,1013904223,1
    while n:
        if n&1:
            x=(a*x+b)&0xffffffff
        a,b=(a*a)&0xffffffff,(a*b+b)&0xffffffff
        n>>=1
    return x


def gap(begin,end,stamps):
    points=[begin]+[t for t in stamps if begin<=t<=end]+[end]
    return max(y-x for x,y in zip(points,points[1:]))


def stream_records(folder,meta,raw,cfg):
    normal=1 if meta['mode']=='K0' else 2
    actors=records(raw,'KA_ACTOR')
    roles={r['role']:r for r in actors}
    expected=set('LXY' + ('H' if cfg['pause'] else '') + ('M' if cfg['bg'] else ''))
    require(set(roles)==expected and len(actors)==len({r['tid'] for r in actors})==len(expected), 'actors')
    window=single(raw,'KA_WINDOW')
    start,end=window['begin'],window['end']
    require(cfg['kind']==7 and end-start==cfg['window']*10**9 and not cfg['warm'], 'bad window')
    usage={r['role']:r for r in records(raw,'KA_USAGE')}
    require(set(usage)==expected,'missing usage')
    all_requests=[]
    table={}
    for name,r in roles.items():
        mask=dict(L=2,X=cfg['mask'],Y=(cfg['mask']&~4)|16,H=8,M=2)[name]
        require(r['mask']==mask and r['normal']==(19 if name=='H' else 120) and
                r['class']==(3 if name=='H' else normal) and r['birth'] and usage[name]['cpu'], 'initial')
        if name=='M':
            table[name]=decode(folder,raw,'sm',['begin','end','work','gap'])
            last=start
            value=work(cfg['bg'])
            for s in table[name]:
                require(last<=s['begin']<s['end'] and s['work']==value and s['gap'], 'M integrity')
                last=s['end']
            continue
        table[name]=req=decode(folder,raw,'s'+name.lower(),REQUEST)
        last=start
        result=work(cfg['work']//8 if name=='H' else cfg['work'])
        for s in req:
            s['role']=name
            s['tid']=r['tid']
            s['wait']=s['got']-s['request']
            ordered(s,'planned request got finish done')
            if s['slept']:
                ordered(s,'request slept sw got')
                require(s['sleeps'] and (mask & 1<<s['sleep_cpu']) and (mask & 1<<s['sw_cpu']), 'wake')
            else:
                require(not s['sleeps'] and not s['sw'],'false wake')
            require(s['request']>=last and s['work']==result and s['gap'] and s['runtime'] and
                    mask & 1<<s['cpu'] and mask & 1<<s['end_cpu'] and
                    s['cls'] in (normal,3) and s['end_cls'] in (normal,3) and
                    s['prio'] in (120,19) and s['end_prio'] in (120,19), f'work, times or classes {s}')
            if name=='H':
                period=cfg['pause']*1000000
                require(s['planned']<end and (s['planned']-start-period//2)%period==0 and
                        s['prio']==s['end_prio']==19 and s['cls']==s['end_cls']==3 and
                        not s['pi_up'] and not s['pi_down'], 'periodic FIFO')
            require(not s['fast'] or (name!='H' and cfg['trylock'] and not s['sleeps']), 'false fast')
            last=s['done']
        all_requests.extend(req)
    ordered_req=sorted(all_requests,key=lambda s:s['serial'])
    require(window['requests']==len(ordered_req),'bad request count')
    prev=start
    n=cfg['hot']
    for index,s in enumerate(ordered_req,1):
        require(index==s['serial'] and prev<=s['got'] and s['sum']==(index-1)*n+(n-1)*n//2,
                f'nonexclusive or corrupt handoff {index}')
        prev=s['finish']
    require(sum(s['pi_up']-s['pi_down'] for s in ordered_req)==0,'unbalanced priority')
    return roles,usage,window,table,ordered_req


def summarize(usage,window,table,seq):
    begin,end=window['begin'],window['end']
    seconds=(end-begin)/1e9
    metrics={}
    groups={}
    for name in ('L','X','Y','H','M'):
        batch=table.get(name,[])
        key='end' if name=='M' else 'done'
        stamps=[s[key] for s in batch if s[key] <= end]
        metrics[name+'_done']=len(stamps)
        metrics[name+'_max_gap']=gap(begin,end,stamps) if batch else 0
        metrics[name+'_rate']=len(stamps)/seconds
        for q in ('cpu','switches','migrations','skipped'):
            metrics[name+'_'+q]=usage.get(name,{}).get(q,0)
        metrics[name+'_peak_compute_gap']=max((s['gap'] for s in batch),default=0)
        if name!='M' and batch:
            groups[name+'_wait']=[s['wait'] for s in batch if s['request']<end]
    arrivals=[s for s in seq if s['request']<end]
    ordinary=[s for s in arrivals if s['role']!='H']
    completed=[s for s in arrivals if s['done']<=end]
    groups['ordinary_wait']=[s['wait'] for s in ordinary]
    groups['owner_hold']=[s['finish']-s['got'] for s in ordinary]
    metrics['ordinary_rate']=sum(s['role']!='H' for s in completed)/seconds
    metrics['throughput']=len(completed)/seconds
    metrics['backlog']=len(arrivals)-len(completed)
    metrics['drained']=len(seq)-len(completed)
    metrics['cpu']=sum(x['cpu'] for x in usage.values())
    metrics['migrations']=sum(x['migrations'] for x in usage.values())
    metrics['switches']=sum(x['switches'] for x in usage.values())
    metrics['pi_up']=sum(s['pi_up'] for s in arrivals)
    metrics['pi_down']=sum(s['pi_down'] for s in arrivals)
    metrics['requests']=len(arrivals)
    metrics['ordinary']=len(ordinary)
    metrics['sleeps']=sum(s['sleeps'] for s in arrivals)
    metrics['blocked']=sum(bool(s['sleeps']) for s in arrivals)
    metrics['ordinary_blocked']=sum(bool(s['sleeps']) for s in ordinary)
    metrics['fast']=sum(s['fast'] for s in ordinary)
    metrics['ext_at_get']=sum(s['cls']==2 for s in arrivals)
    metrics['rt_at_get']=sum(s['cls']==3 for s in arrivals)
    metrics['same_handoff']=sum(a['end_cpu']==b['cpu'] for a,b in zip(arrivals,arrivals[1:]))
    metrics['same_pct']=metrics['same_handoff']*100/max(1,len(arrivals)-1)
    metrics['sw_same']=sum(b['slept'] and a['end_cpu']==b['sw_cpu'] for a,b in zip(arrivals,arrivals[1:]))
    metrics['after_H']=sum(a['role']=='H' and b['role']!='H' for a,b in zip(arrivals,arrivals[1:]))
    metrics['before_H']=sum(a['role']!='H' and b['role']=='H' for a,b in zip(arrivals,arrivals[1:]))
    if metrics['after_H']:
        groups['after_H_wait']=[b['wait'] for a,b in zip(arrivals,arrivals[1:])
                                if a['role']=='H' and b['role']!='H']
    return metrics,groups

def trace_checks(p,a,roles,seq,raw):
    events,pi=trace(raw,a)
    bytid={v['tid']:v for v in roles.values()}
    counts=Counter()
    timeline=[]
    proof=defaultdict(list)
    def request(e,role):
        hits=[s for s in seq if s['tid']==e[role] and s['request']<=e['ns']<=s['done']]
        require(len(hits)==1,f'{role} outside transaction {e}')
        return hits[0]
    for e in sorted(events,key=lambda e:e['ns']):
        what=e['action']
        require(e['lock']==p['a'] and e['epoch']==0,'stream A only')
        for who in ('owner','waiter'):
            require(not e[who] or bytid[e[who]]['birth']==e[who[0]+'birth'],'generation')
        if what=='release':
            tx=request(e,'owner')
            require(tx['finish']<=e['ns']<=tx['done'],'release order')
        if what in ('original','bridge','rebind'):
            w=request(e,'waiter')
            require(e['ns']<=w['got'] and w['slept'] and w['role']!='H','no ordinary sleep')
            if what=='rebind':
                require(e['before'] in bytid and bytid[e['before']]['birth']==e['after'] and
                        w['slept']<=e['ns'], 'handoff generation')
                if e['before']!=e['owner']:
                    counts['changed_owner']+=1
            proof[e['owner'],e['waiter']].append((e['ns'],w['serial'],what))
        if what in ('write','nest_dsq'):
            w=request(e,'waiter')
            links=[x for x in proof[e['owner'],e['waiter']] if x[1]==w['serial']]
            require(links and e['ns']<w['got'] and e['prio']>=100, 'no current pressure')
            origin=links[-1][2]
            counts[what+'_'+origin]+=1
            if what=='write':
                o=request(e,'owner')
                require(o['role']!='H' and o['got']<=e['ns']<=o['done'] and
                        0<e['after']-e['before']<=p['grant'] and e['after']<=20000000+p['cap']
                        and e['cpu'] in range(6) and bytid[e['owner']]['mask'] & (1<<e['cpu']),
                        f'bad actual running grant {e} {o}')
                require(any(q['kind']==8 and q['owner']==e['owner'] and q['before']==e['before']
                            and q['after']==e['after'] and e['ns']<=q['ns']<=o['done'] for q in pi),
                        'unpaired grant')
                following=next((s for s in seq if s['role']=='H' and s['request']>e['ns']),None)
                if following and following['request'] < o['finish']:
                    counts['write_before_H_inside']+=1
            else:
                require(e['mask']==bytid[e['waiter']]['mask'] and e['selected']==e['anchor'] and
                        e['mask'] & 1<<e['selected'],'unallowed CPU')
                counts['dsq_first_run']+=int(e['ns']<=w['sw'] and w['sw_cpu']==e['selected'])
                counts['dsq_got']+=int(w['cpu']==e['selected'])
                if w['serial']>1 and seq[w['serial']-2]['role']=='H':
                    counts['dsq_after_H']+=1
            timeline.append(e)
    require(len(timeline)==a['write']+a['nest_dsq'], 'actions')
    return dict(counts)


def analyze(folder):
    meta,raw,cfg=load(folder)
    p,a=config(folder,raw,cfg)
    actors,usage,window,table,seq=stream_records(folder,meta,raw,cfg)
    if meta['mode']!='K0':
        require(a['release']==len(seq), 'missing release')
        if meta['mode']=='K5':
            require(not a['rebind'],'K5 rebind')
    metrics,groups=summarize(usage,window,table,seq)
    if p['trace']:
        metrics.update(trace_checks(p,a,actors,seq,raw))
    return meta,raw,cfg,p,a,metrics,groups


if __name__=='__main__':
    for d in sys.argv[1:]:
        m,_,c,p,a,v,g=analyze(d)
        print(Path(d).name,p['mode'],v['requests'],v['pi_up'],v['ordinary_rate'],
              v['M_rate'],a['rebind'],a['write'],a['nest_dsq'],a['deny'],
              {k:v[k] for k in v if k.startswith(('write_','dsq','nest_dsq','changed_'))})
