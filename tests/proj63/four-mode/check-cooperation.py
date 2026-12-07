"""Verify measured policy decisions on two extra traced cold boots."""
import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'route-stage1'))
from audit import check, numeric, one
from pressure import check_pressure

def review(run):
    manifest=json.loads((run/'manifest.json').read_text())
    check(manifest['pilot'] and manifest['rows']==[['coop','both']], 'trace-only control plan')
    for arm in ('coop','both'):
        ref=json.loads((run/f'01-{arm}.json').read_text())
        raw=(run/f'01-{arm}.serial.txt').read_bytes()
        check(ref['complete'] and ref['exit']==0 and ref['errors']==[] and
              hashlib.sha256(raw).hexdigest()==ref['sha256'], 'actual boot and serial identity')
        text=raw.decode().replace('\r','')
        lines=text.splitlines()
        sem=[numeric(l) for l in lines if 'P63ROUTE trial=' in l]
        events=[numeric(l) for l in lines if l.startswith('MUTEX_PI ns=')]
        check(len(sem)==8 and 'MUTEX_PI_STATUS lost=0 map_failed=0' in lines,'complete capture')
        for r in sem:
            check(r['class_before']==2 and r['class_after']==2 and r['base']==r['after']==120,'EXT restored')
            wait=one([e for e in events if e['kind']==1 and e['owner']==r['low'] and
                      e['waiter']==r['high'] and r['ns_req']<=e['ns']<=r['ns_release']], 'real pressure')
            matching=[e for e in events if e['owner']==r['low'] and e['lock']==wait['lock']]
            if arm=='both':
                donor=one([e for e in matching if e['kind']==2 and e['donor']==r['high']], 'verified donor')
                restore=one([e for e in matching if e['kind']==3 and e['donor']==0], 'real withdrawal')
                check(r['class_wait']==3 and r['waiting']==19 and
                      wait['ns']<=donor['ns']<restore['ns'] and
                      not any(e['kind']==8 and donor['ns']<=e['ns']<=restore['ns'] for e in matching),
                      'kernel PI owns RT interval, no actual duplicate grant')
            else:
                check(r['class_wait']==2 and r['waiting']==120 and
                      not any(e['kind'] in (2,3) for e in matching), 'unboosted kernel priority')
        grants=check_pressure(text)
        check(grants>0,'ordinary EXT workloads receive actual grants')
        print(f'{arm}: 8 FIFO intervals; {grants} positively linked ordinary EXT grants')
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    review(p.parse_args().run)
