"""Classify the four controlled EXT owner intervals of each traced boot."""
import collections
import csv
from pathlib import Path
import sys
sys.path.insert(0, str(Path.cwd() / 'tests/proj63/route-stage1'))
from audit import numeric

matrix = Path(sys.argv[1])
out = csv.writer(sys.stdout)
out.writerow('boot trial owner waiter pressure_stamp decision witness public_wait first_public action class'.split())
for path in sorted(matrix.glob('*-trace/serial.txt')):
    lines = path.read_text().splitlines()
    if 'MUTEX_PI_STATUS lost=0 map_failed=0' not in lines:
        print('NOT CLASSIFIABLE:',path, file=sys.stderr)
        continue
    events = [numeric(x) for x in lines if x.startswith('MUTEX_PI ns=')]
    for v in (numeric(x) for x in lines if 'P63ACTION trial=' in x):
        local = [x for x in events if x['lock']==v['lock'] and x['owner']==v['owner'] and v['held']<=x['ns']<=v['work_end']]
        workers = {w['tid']:w for w in (numeric(l) for l in lines if 'P63WAITER trial=' in l) if w['trial']==v['trial']}
        actions = [x for x in local if x['kind']==8 and x['site']==4]
        reads = [x for x in local if x['kind']==15]
        assert len(actions)==len(reads)
        first = min((x['ns'] for x in local if x['kind']==1),default=0)
        for i,(read,act) in enumerate(zip(reads, actions)):
            assert read['ns']<=act['ns'] and (not i or actions[i-1]['ns']<read['ns'])
            stamp,decision=read['before'],read['after']
            sources=[x for x in local if x['kind']==14 and x['before']==stamp and x['ns']<=decision]
            tid=wait=pre=0
            category='unresolved'
            if len(sources)==1:
                tid=sources[0]['waiter']
                pre=sources[0]['ns']
                waits=[x for x in local if x['kind']==1 and x['waiter']==tid]
                ends=[x for x in events if x['kind']==4 and x['lock']==v['lock'] and x['owner']==v['owner'] and x['waiter']==tid and x['ns']>=pre]
                if len(waits)==1 and ends:
                    wait=waits[0]['ns']
                    if min(x['ns'] for x in ends)<=decision or decision-stamp>200000000:
                        category='expired'
                    elif tid in workers and read['result']>0 and workers[tid]['req']<=stamp<=pre<=decision<=act['ns']<workers[tid]['acq'] and min(x['ns'] for x in ends)>act['ns']:
                        category='new-before-WAIT' if wait>decision else 'existing-WAIT'
            out.writerow([path.parent.name,v['trial'],v['owner'],tid,stamp,decision,pre,wait,first,act['ns'],category])
