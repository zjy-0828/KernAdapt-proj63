#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Report all cold boots, timing eligibility and balanced paired comparisons.

The unit of comparison is one boot (not one request). Counters have no
intrinsic direction. Positive changes on costs and rates mean improvements.
"""
from collections import defaultdict
from pathlib import Path
from statistics import median
import argparse
import csv
import json
from formal import entries, plan_at, run, ALL
from receipt import require, read, sha


def out_csv(path, rows, first=()):
    fields = list(first) + sorted(set().union(*rows) - set(first))
    with path.open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields, lineterminator='\n', extrasaction='raise')
        w.writeheader()
        w.writerows(rows)


def spread(v):
    if not v:
        return dict(n=0)
    x=sorted(v)
    mid=len(x)//2
    q1=median(x[:mid] or x)
    q3=median(x[-mid:] or x)
    return dict(n=len(x),median=median(x),min=x[0],max=x[-1],q1=q1,q3=q3,iqr=q3-q1)


def recorded_sum(values):
    """Preserve the archived left-to-right arm totals across Python versions.

    Python 3.12 changed sum() for floats. Only the descriptive CSV total
    needs the historical rounding order. Do not round individual observations.
    """
    total = 0
    for value in values:
        total += value
    return total


def flatten(record):
    v={'boot.wall_ns':record['elapsed_ns'],'boot.host_cpu_ns':record['meta']['host_cpu_ns'],
       'boot.G':record['G']}
    for prefix,block in (('m','metrics'),('a','actions'),('boot','meter')):
        for key,value in record[block].items():
            require(isinstance(value,(float,int)), 'non-numeric '+key)
            v[f'{prefix}.{key}']=value
    for name,cell in record['cells'].items():
        for k,val in cell.items():
            if k!='precise':
                v[f't.{name}.{k}']=val
    return v


def directions(key):
    """Return units for the paired statistic. Neutral deltas do not count as wins."""
    if key.startswith('t.'):
        kind,endpoint,stat=key.split('.')
        if stat=='n' or endpoint in ('window_ns','overlap'):
            return 'delta'
        return 'lower_pct'
    if key.startswith('boot.') and key!='boot.G':
        return 'lower_pct'
    if key=='m.same_pct':
        return 'pp'
    if key=='m.throughput' or key.endswith('_rate'):
        return 'higher_pct'
    if key in ('m.helper_cpu','m.jobs','m.helper_runs','m.service_start','m.service_stop',
               'm.cpu','m.switches','m.migrations','m.backlog','m.drained') or key.endswith(
                   ('_cpu','_max_gap','_peak_compute_gap','_switches','_migrations','_skipped')):
        return 'lower_pct'
    return 'delta'


def compare(left,right,unit):
    if unit in ('delta','pp'):
        return right-left
    if left<=0 or right<0:
        return None
    sign=1 if unit=='higher_pct' else -1
    return sign*(right-left)*100/left


def qualify(boots):
    """Two exposures for stability, all fourteen exposures for precision."""
    a,b=boots[:2]
    endpoints=set(a['cells'])
    require(len(boots)==14 and all(set(r['cells'])==endpoints for r in boots),'endpoint drift')
    for k in sorted(endpoints):
        p,q=a['cells'][k]['p50'],b['cells'][k]['p50']
        stable=min(p,q)>0 and max(p,q)*100<=min(p,q)*105
        bad=[f'screen-{i+1}' if i<2 else f'block-{i-1}' for i,r in enumerate(boots)
             if not r['cells'][k]['precise']]
        yield dict(endpoint=k,screen1=p,screen2=q,
                   drift_pct=abs(q-p)*100/min(p,q) if min(p,q)>0 else None,
                   stable=int(stable),failed_clock=len(bad),failed_ids='|'.join(bad),
                   precise=int(not bad),qualified=int(stable and not bad))


def segment_clocks(boots,segment):
    """Separate precision diagnostics from the unfulfilled 14-boot gate."""
    initial=segment=='initial'
    labels=(['screen-1','screen-2'] if initial else [])+[
        f'block-{n}' for n in (range(1,10) if initial else range(10,13))]
    require(segment in ('initial','resumed') and len(boots)==len(labels),
            'wrong number of measurements in restart segment')
    endpoints=set(boots[0]['cells'])
    require(all(set(r['cells'])==endpoints for r in boots),'segment endpoint drift')
    for k in sorted(endpoints):
        bad=[label for label,r in zip(labels,boots) if not r['cells'][k]['precise']]
        p=q=drift=stable=None
        if initial:
            p,q=[r['cells'][k]['p50'] for r in boots[:2]]
            stable=int(min(p,q)>0 and max(p,q)*100<=min(p,q)*105)
            drift=abs(q-p)*100/min(p,q) if min(p,q)>0 else None
        yield dict(endpoint=k,screen1=p,screen2=q,drift_pct=drift,stable=stable,
                   failed_clock=len(bad),failed_ids='|'.join(bad),precise=int(not bad),
                   local_pass=int(bool(stable) and not bad),qualified=0)


def pair_summary(x,y,unit,*,expected=12):
    require(len(x)==len(y)==expected,'missing paired arm')
    vals=[compare(a,b,unit) for a,b in zip(x,y)]
    head=dict(benchmark=median(x),treatment=median(y))
    signed=[v for v in vals if v is not None]
    if unit!='delta':
        head.update(improved=sum(v>0 for v in signed),equal=sum(v==0 for v in signed),
                    worse=sum(v<0 for v in signed),undefined=expected-len(signed))
    return {**head,**spread(signed)},vals


class Analysis:
    def __init__(self):
        self.boots=[]
        self.times=[]
        self.arms=[]
        self.pairs=[]
        self.changes=[]
        self.gates=[]
        self.manifest={}
        self.serials=set()
        self.spans=defaultdict(list)

    def include(self,root,raw_replay=True):
        if raw_replay:
            plan,data=run(root,True)
        else:
            plan,data=plan_at(root,False),read(root/'measurements.json')
        table={}
        require(set(data)=={k for k,*_ in entries(plan)},'unexpected ledger entries')
        for key,name,phase,idx,pos,arm,job in entries(plan):
            r=data[key]
            s=r['meta']['serial']
            require(s not in self.serials,'duplicate record')
            self.serials.add(s)
            self.spans[r['host_boot']].append((r['start'],r['end']))
            meta=dict(scene=name,phase=phase,block=idx,pos=pos,arm=arm,path=key,
                      serial=s,mode=r['meta']['mode'],kernel=r['meta']['kernel'])
            v=flatten(r)
            self.boots.append({**meta,**v})
            for endpoint,cell in sorted(r['cells'].items()):
                self.times.append({**meta,'endpoint':endpoint,'G':r['G'],**cell})
            table[name,phase,idx,arm]=(r,v)
        for scene in plan['names']:
            require(scene not in self.manifest,'two batches for one workload')
            self.manifest[scene]=dict(plan=sha(root/'plan.json'),measurements=sha(root/'measurements.json'),
                artifacts=plan['artifacts'],host_boot=plan['host_boot'],pin=plan['pin'])
            self.one_scene(scene,plan['scenes'][scene],table)

    def one_scene(self,name,spec,table,*,segment=None):
        # The registered 12-pair analysis remains the only path with timing eligibility.
        blocks={None:range(1,13),'initial':range(1,10),'resumed':range(10,13)}[segment]
        screens=0 if segment=='resumed' else 2
        meta={} if segment is None else {'segment':segment}
        gates={}
        values={}
        for arm in spec['arms']:
            exposures=[table[name,'screen',i,arm] for i in range(1,screens+1)]
            exposures.extend(table[name,'blocks',i,arm] for i in blocks)
            records=[r for r,v in exposures]
            diagnostics=qualify(records) if segment is None else segment_clocks(records,segment)
            for g in diagnostics:
                gates[arm,g['endpoint']]=g['qualified']
                self.gates.append(dict(scene=name,arm=arm,**meta,**g))
            series=[v for r,v in exposures[screens:]]
            require(all(v.keys()==series[0].keys() for v in series),'boot measurement schema drift')
            values[arm]={k:[v[k] for v in series] for k in sorted(series[0])}
            for key,x in values[arm].items():
                q=gates[arm,key.split('.')[1]] if key.startswith('t.') else None
                self.arms.append(dict(scene=name,arm=arm,metric=key,qualified=q,**meta,sum=recorded_sum(x),**spread(x)))
        for pair in spec['pairs']:
            ref,new=pair.split('/')
            for key in sorted(values[ref].keys() & values[new].keys()):
                x,y=values[ref][key],values[new][key]
                unit=directions(key)
                if key.startswith('t.'):
                    ep=key.split('.')[1]
                    gate=min(gates[ref,ep],gates[new,ep])
                else:
                    gate=None
                label=dict(scene=name,pair=pair,metric=key,unit=unit,qualified=gate,**meta)
                summary,vals=pair_summary(x,y,unit,expected=len(blocks))
                self.pairs.append({**label,**summary})
                for i,a,b,v in zip(blocks,x,y,vals):
                    self.changes.append(dict(**label,block=i,benchmark=a,treatment=b,
                                             change=v,raw_delta=b-a))

    def export(self,output):
        for spans in self.spans.values():
            seq=sorted(spans)
            require(all(a<b<c<d for (a,b),(c,d) in zip(seq,seq[1:])), 'overlapping sessions')
        output.mkdir(parents=True,exist_ok=False)
        begin=['scene','phase','block','pos','arm','path']
        first=['scene','pair','metric','unit','qualified']
        out_csv(output/'boots.csv',self.boots,begin)
        out_csv(output/'times.csv',self.times,begin+['endpoint','n','G','precise','mean','p50','p95','p99','maximum'])
        out_csv(output/'gates.csv',self.gates,['scene','arm','endpoint','qualified'])
        out_csv(output/'arms.csv',self.arms,['scene','arm','metric','qualified','n','median','min','max'])
        out_csv(output/'pairs.csv',self.pairs,first+['n','median','improved','equal','worse','undefined'])
        out_csv(output/'differences.csv',self.changes,first+['block','benchmark','treatment','change'])
        (output/'inputs.json').write_text(json.dumps(self.manifest,indent=2,sort_keys=True)+'\n')
        print(len(self.boots),'boots,',len(self.times),'timings,',len(self.pairs),'comparisons,',
              sum(g['qualified'] for g in self.gates),'of',len(self.gates),'timing series eligible')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    p.add_argument('roots',nargs='+',type=Path)
    p.add_argument('--ledger-only',action='store_true',help='skip raw replay for inspection only')
    p.add_argument('--all',action='store_true')
    a=p.parse_args()
    obj=Analysis()
    for root in a.roots:
        obj.include(root,not a.ledger_only)
    if a.all:
        require(set(obj.manifest)==set(ALL) and len(obj.boots)==560,'must be eight complete workloads')
    obj.export(a.output)


if __name__=='__main__':
    main()
