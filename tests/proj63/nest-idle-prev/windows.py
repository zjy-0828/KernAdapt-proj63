"""Recompute every timed window from immutable guest output and check lifecycles."""
import csv
import json
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'phase4-search'))
from experiment import points, sha
out=csv.writer(sys.stdout)
out.writerow('batch boot window operations tps p99_upper_us p999_upper_us zero_progress jain cpu_pct'.split())
ids=set()
for batch in ('perf','isolated'):
    for name in ('1-off','2-on','3-on','4-off'):
        root=Path(sys.argv[1])/batch
        meta=json.loads((root/(name+'.json')).read_text())
        ids.add((meta['elf'],meta['kernel']))
        serial=root/(name+'.txt')
        text=serial.read_text()
        if (meta['rc']!=0 or meta['serial']!=sha(serial) or meta['mode']!=name.split('-')[1] or
            f'ROUTE_DONE id={name} arm=both active=enabled final=disabled' not in text or
            'MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1' not in text or
            'reboot: Power down' not in text or re.search(r'Kernel panic|BUG:|Oops:|WARNING:.* at ',text)):
            raise ValueError('identity or lifecycle '+name)
        windows=points(text)
        if windows!=meta['windows']:raise ValueError('raw replay '+name)
        for key,v in windows.items():
            out.writerow([batch,name,key,v['ops'],v['tps'],v['p99'],v['p999'],v['zero'],v['jain'],v['guest_cpu_pct']])
if len(ids)!=1:raise ValueError('mixed ELF or kernel')
