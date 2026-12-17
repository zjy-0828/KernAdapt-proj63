"""Check frozen, fully disabled F against its enabled sources and guest observations."""
import argparse
import csv
import gzip
import json
from pathlib import Path
import re
from candidate import LAB, ROOT
from checked import require_checked
from general_check import replay
from stats import capture, COLUMNS, EXTRA
from verify_images import inspect, manifest, require

def verify(label, dump=False):
    require(re.fullmatch('[a-z0-9-]+',label), 'invalid control name')
    path=LAB/'images'/label/'Z'
    boot=LAB/'raw'/label
    info=inspect(path/'bzImage')
    expected=json.loads((ROOT/'evidence/proj63/2026-12-16-latency/checks/selected-core.json').read_bytes())
    require(info['candidate']==expected and not info['pi'], 'source or switches')
    sources=manifest(path/'source.sha256')
    for fn,h in expected['output'].items():
        require(sources.get(fn)==h,fn)
    require('ww_rt_mutex.o' not in info['members'], 'PI wrapper in disabled build')
    require(not re.search(r'\bproj63_(?:guard_|rwsem_|thread_rwlock|late_owner|wait_remote)',
                          (path/'System.map').read_text()), 'unexpected linked PI path')
    require_checked(boot,path/'bzImage')
    state=replay(boot)
    cfg=state['config']
    require(state['rows_ok'] and cfg['pi']=='00000' and cfg['service_cpu'] is None and
            cfg['mask']==0xfffffff and (cfg['warm'],cfg['n'],cfg['u'])==(8,64,10000),
            'unexpected execution')
    if dump:
        with gzip.open(boot/'timestamps.csv.gz','xt',newline='',compresslevel=2) as f:
            output=csv.writer(f)
            output.writerow(['boot','warmup',*COLUMNS,*EXTRA,'wait_ns'])
            rows=capture(boot,output)
    else:
        rows=capture(boot)
    require(len(rows)==52 and len({k[0] for k in rows})==28, 'missing cases')
    require(all(v['pi']=='00000' for v in rows.values()), 'unexpected PI state')
    require(state['inputs'][str(path/'bzImage')]==info['image_sha256'], 'guest binary identity')
    n=sum(g['count'] for g in rows.values())
    print('Disabled F / KVM / compatibility only')
    print('image',info['image_sha256'])
    print('config',info['config_sha256'])
    print('patches',len(expected['patches']),'sources',len(expected['output']),
          'pi',cfg['pi'],'service',cfg['service_cpu'])
    print('cases=28 strata=52 measured=%d warmup=%d rows_ok=1' % (n,52*cfg['warm']))
    if dump:
        (boot/'image.json').write_text(json.dumps(info,indent=2)+'\n')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('label',nargs='?',default='release-off')
    p.add_argument('--dump',action='store_true')
    a=p.parse_args()
    verify(a.label,a.dump)
