"""Account for costs outside H's attempt-to-acquire window, without subtracting any."""
from argparse import ArgumentParser
from collections import defaultdict
from csv import DictReader, DictWriter
from itertools import combinations
import json
from pathlib import Path
from statistics import median

from stats import pairs

# Report independent quantiles. A sum of percentiles is not a latency.
ITEMS = ('h_wait_ns', 'handoff_ns', 'got_minus_all_releases_ns', 'ready_ns',
         'x_wait_ns', 'both_done_from_first_ns', 'all_recorded_from_h_ns',
         'last_m_from_h_ns', 'l_work_overlap_ns')
COUNTS = ('h_nv_any', 'x_attempt_first', 'x_got_first', 'h_got_first',
          'l_work_overlap', 'last_m_after_h')
FIELDS = ('p50','p95','p99','maximum')


def load(p):
    with p.open() as f:
        yield from DictReader(f)


def save(dest,rows):
    with dest.open('w') as f:
        w=DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def require(ok,label):
    if not ok:
        raise ValueError(label)


def key(row):
    return row['boot'],int(row['id']),int(row['loops'])


def main(root, dest, readers, phases=None, stats=None):
    plan=json.loads((root/'plan.json').read_text())
    arms=list(plan['images'])
    blocks=range(1,len(plan['order'])+1)
    phases=phases or root.with_name(root.name+'-phases')
    stats=stats or root.with_name(root.name+'-stats')
    ref={key(x):x for x in load(stats/'boots.csv')}
    groups=defaultdict(dict)
    for x in load(phases/'phases.csv'):
        if x['metric'] not in ITEMS:
            continue
        k=key(x)
        m=x['metric']
        require(k in ref and m not in groups[k],(k,m))
        groups[k][m]={f:int(x[f]) for f in FIELDS}
        if m=='h_wait_ns':
            for f,v in groups[k][m].items():
                require(int(ref[k]['max' if f=='maximum' else f])==v, (k,f))
    events={key(x):x for x in load(phases/'cases.csv')}
    require(groups.keys()==ref.keys()==events.keys(), 'strata')
    for k,row in events.items():
        for a,b in [('h_nv_any','h_sleeps'),('x_got_first','x_first'),
                    ('l_work_overlap','overlapping_readers')]:
            require(int(row.get(a) or 0)==int(ref[k][b]),(k,a))
    if readers:
        check={
            'h':'h_wait_ns', 'tail':'handoff_ns','overlap':'l_work_overlap_ns',
            'all':'all_recorded_from_h_ns','m_finish':'last_m_from_h_ns',
        }
        seen=set()
        long=max(k[2] for k in ref)
        for x in load(readers/'boots.csv'):
            k=key(x)
            require(k not in seen and k[2]==long, k)
            seen.add(k)
            for item,m in check.items():
                for f,q in zip(FIELDS,(50,95,99,100)):
                    require(groups[k][m][f]==int(x[item+'_'+str(q)]),(k,m,f))
            require(int(events[k]['last_m_after_h'])==int(x['m_after_h']),k)
            require(int(events[k]['l_work_overlap'])==int(x['any_overlap']),k)
        require(seen=={k for k in ref if k[1] in (12,20,24,25,26,27) and k[2]==long},
                'reader coverage')
        print('Independent two-reader phase replays',len(seen),'strata, 20 quantiles and 2 counts each')
    levels=[]
    deltas=[]
    for i,l in sorted({(i,l) for boot,i,l in groups if l}):
        index={(b,a):(f'{b:02}-{a}',i,l) for b in blocks for a in arms}
        metrics=groups[next(iter(index.values()))]
        require(all(groups[k].keys()==metrics.keys() for k in index.values()),(i,l))
        for a in arms:
            take=[index[b,a] for b in blocks]
            row=dict(id=i,loops=l,arm=a,n=sum(int(events[k]['count']) for k in take))
            for event in COUNTS:
                value=[events[k].get(event) for k in take]
                row[event]=sum(map(int,value)) if all(z not in ('',None) for z in value) else ''
            for m in ITEMS:
                for f in FIELDS:
                    row[m+'_'+f]=((max if f=='maximum' else median)(groups[k][m][f] for k in take)
                                  if m in metrics else '')
            levels.append(row)
        for a,b in combinations(arms,2):
            for m in metrics:
                if m in ('l_work_overlap_ns','got_minus_all_releases_ns','ready_ns'):
                    continue
                values=[{j:groups[index[k,j]][m] for j in (a,b)} for k in blocks]
                for f in ('p50','p99'):
                    if all(min(r[a][f],r[b][f])>0 for r in values):
                        deltas.append(dict(id=i,loops=l,base=a,test=b,metric=m,rank=f,**pairs(values,a,b,f)))
    dest.mkdir(exist_ok=True,parents=True)
    save(dest/'role-levels.csv',levels)
    save(dest/'role-pairs.csv',deltas)
    print(len(events),'strata',len(levels),'role summaries',len(deltas),'paired costs')


if __name__=='__main__':
    p=ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('dest',type=Path)
    p.add_argument('--readers',type=Path)
    p.add_argument('--phases',type=Path)
    p.add_argument('--stats',type=Path)
    a=p.parse_args()
    main(a.root,a.dest,a.readers,a.phases,a.stats)
