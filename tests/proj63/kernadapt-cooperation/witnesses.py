#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Relational views for human audit. Always generated from immutable cold boots."""
from collections import Counter
from pathlib import Path
import argparse
import json
from stats import out_csv
from raw import single, records
from suite import reader,stream,actions,read,require,run_diagnostics
from receipt import sha


def describe(qa,out,verify=True):
    if verify:
        run_diagnostics(qa,True)
    out.mkdir(parents=True,exist_ok=False)
    data=read(qa/'summary.json')
    people=[]
    events=[]
    samples=[]
    peers=[]
    readers=[]
    clients=[]
    boots=[]
    chain=[]
    for tag,settings in read(qa/'plan.json').items():
        d=qa/tag
        test=settings['test']
        serial=sha(d/'serial.log')
        require(serial==data[tag]['serial'],'mismatched boot')
        raw=(d/'serial.log').read_text()
        key=dict(boot=tag,mode=settings['mode'])
        boots.append({**key,**data[tag]})
        if test not in ('mutex','stream','reader'):
            continue
        roles=records(raw,'KA_ACTOR')
        people.extend({**key,**v} for v in roles)
        if test=='reader':
            meta,raw,c,p,a,obj,svc,actors,rows=reader.analyze(d)
            for x in rows:
                readers.append({**key,'sem':hex(obj['sem']),'kind':obj['type'],
                                **x,**reader.characterize(x)})
            for e in records(raw,'KA_PEER',('sem','primary_guard','peer_guard')):
                for k in ('sem','primary_guard','peer_guard'):
                    e[k]=hex(e[k])
                peers.append(dict(**key,**e))
            continue
        bounds=[]
        if test=='mutex':
            meta,raw,c,p,a,rows,joins=actions.analyze(d)
            locks=single(raw,'KA_LOCK')
            for i,s in enumerate(rows):
                bounds.append(s['l_held'])
                j=joins[i] if joins else {}
                samples.append({**key,**locks,**s,**j})
        else:
            meta,raw,c,p,a,v,g=stream.analyze(d)
            actors,usage,w,table,seq=stream.stream_records(d,meta,raw,c)
            for row in seq:
                clients.append({**key,**row,'birth':actors[row['role']]['birth'],
                                'mask':actors[row['role']]['mask'],'lock':hex(p['a']),
                                'over_end':int(row['done']>w['end'])})
        if not p['trace']:
            continue
        actual,pi=actions.trace(raw,a)
        timeline=[{'origin':'KA_EVENT',**e} for e in actual] + [{'origin':'MUTEX_PI',**e} for e in pi]
        for e in sorted(timeline,key=lambda e:e['ns']):
            stamp=e['ns']
            e['lock']=hex(e['lock'])
            e['backend']=hex(e['backend'])
            extra={}
            if test=='mutex':
                # Reset is a quiescent event between iterations, not a held interval.
                if e.get('action')!='reset':
                    extra['index']=sum(b<=stamp for b in bounds)-1
                    require(extra['index']>=0,'event before first owner')
            else:
                for k in ('owner','waiter'):
                    if not e.get(k):
                        continue
                    hit=[x['serial'] for x in seq if x['tid']==e[k] and x['request']<=stamp<=x['done']]
                    require(len(hit)<=1,'ambiguous stream join')
                    if hit:
                        extra[k+'_tx']=hit[0]
            events.append({**key,**extra,**e})
        if tag=='chain-K4':
            for row in rows:
                i=row['index']
                raw_events=[e for e in events if e['boot']==tag and e.get('index')==i]
                markers=[dict(origin='samples.bin',ns=row[k],label=k) for k in
                         'l_held x_b_held x_try x_sleep x_block h_try h_block h_signal h_return l_allow l_start m_go m_start m_end l_end l_drop x_switch x_got x_end x_drop x_b_drop'.split()]
                markers.extend(dict(label=(e['action'] if 'action' in e else f"pi_{e['kind']}"),**e)
                               for e in raw_events)
                for e in sorted(markers,key=lambda x:x['ns']):
                    chain.append({**key,'index':i,'relative_ns':e['ns']-row['l_held'],**e})
    for name,rows,first in [('boots',boots,['test','serial']),('actors',people,['role','tid','birth']),
            ('mutex',samples,['index','a','ab','b','bb','source','write','dsq','selected','switch','got']),
            ('events',events,['index','ns','origin','kind','action','owner','waiter','donor','lock','backend']),
            ('stream',clients,['serial','role','tid','birth','request','got','done']),
            ('readers',readers,['index','kind','sem','h_guard','count','eligible','delayed']),
            ('peer',peers,['epoch','action','ns','end','sem','peer','load_tid']),
            ('timeline',chain,['index','ns','relative_ns','origin','label'])]:
        out_csv(out/(name+'.csv'),rows,['boot','mode',*first])
        print(name,len(rows))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('qa',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    describe(args.qa,args.out)
