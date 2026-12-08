"""Summarize whole cold boots. Samples inside a boot share a kernel instance."""
import argparse
import csv
import hashlib
import json
import re
import statistics
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument('directory', type=Path)
p.add_argument('--frozen-d', help='SHA256 of frozen D. Requires --combined-e.')
p.add_argument('--combined-e', help='SHA256 of the combined E executable.')
a = p.parse_args()
assert bool(a.frozen_d) == bool(a.combined_e)
rows = []
for boot in sorted(a.directory.glob('*/boot.json')):
    meta = json.loads(boot.read_text())
    raw = (boot.parent / 'serial.txt').read_bytes()
    assert meta['exit'] == 0 and hashlib.sha256(raw).hexdigest() == meta['serial_sha']
    s = raw.decode().replace('\r', '')
    arm = {'off':'off', 'on':'D', 'trace':'E'}[meta['mode']]
    assert f'FAST_BEGIN arm={arm} state=enabled ops=lockcoop' in s
    assert f'FAST_DONE arm={arm} final=disabled' in s and 'reboot: Power down' in s
    assert not re.search(r'BUG:|Oops:|Kernel panic|WARNING:.* at ',s)
    if a.frozen_d:
        assert arm in ('D','E')
        sha = a.frozen_d if arm=='D' else a.combined_e
        assert s.count('FAST_PROGRAM ' + sha + ' ') == 1
        assert ('extra=--pi-gate-urgent --nest-prefer-idle-prev' in s) == (arm=='E')
    if arm != 'off':
        target = 'mutex_lock slow_only=0' if arm == 'D' else 'proj63_mutex_lock_slowpath slow_only=1'
        if arm == 'E' or not a.frozen_d:
            assert s.count('MUTEX_ORDINARY_TARGET symbol=' + target) == 1
        else:
            assert 'MUTEX_ORDINARY_LINK hook=lock_enter tracing=1' in s
        assert s.count('MUTEX_ORDINARY_LINK hook=') == 3
    pairs = re.findall(r'P63FAST lock=(\w+) pairs=(\d+) elapsed_ns=(\d+)',s)
    assert len(pairs)==5 and len({x[0] for x in pairs})==1 and all(x[1]=='10000' for x in pairs)
    rounds = [dict(re.findall(r'(\w+)=([0-9]+)',line)) for line in s.splitlines() if 'P63ROUTE trial=' in line]
    assert [int(x['trial']) for x in rounds]==list(range(8))
    assert all(x['base']==x['before']==x['after']=='120' and x['waiting']=='19' for x in rounds)
    latency = [int(x['ns_acquire'])-int(x['ns_req']) for x in rounds]
    assert all(v>0 for v in latency)
    rows.append(dict(boot=boot.parent.name,arm=arm,kernel=meta['kernel_sha'],initrd=meta['initrd_sha'],
                     ns_per_pair=statistics.median(int(t)/int(n) for _,n,t in pairs),
                     median_wait_ns=statistics.median(latency), max_wait_ns=max(latency)))
assert len({(r['kernel'],r['initrd']) for r in rows})==1
expected = ['D','E','E','D'] if a.frozen_d else ['off','D','E','E','D','off']
assert [r['arm'] for r in rows] == expected
with (a.directory/'boots.csv').open('w',newline='') as fp:
    w=csv.DictWriter(fp,fieldnames=list(rows[0]))
    w.writeheader();w.writerows(rows)
for arm in dict.fromkeys(expected):
    group=[r for r in rows if r['arm']==arm]
    print(arm, 'nboots',len(group),'median_of_boot_medians_pair_ns',statistics.median(r['ns_per_pair'] for r in group),
          'median_of_boot_medians_wait_ns',statistics.median(r['median_wait_ns'] for r in group))
