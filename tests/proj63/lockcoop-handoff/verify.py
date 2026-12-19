# SPDX-License-Identifier: MIT
"""Verify the summary or replay a separately supplied TCG archive. No guest binary or archived script runs."""
import csv
import sys
from pathlib import Path

from archive import unpack
from handoff import inspect, jobs, replay, report
from receipt import check, require, sha

here = Path(__file__).resolve().parent
tmp = Path(sys.argv[1])
data = tmp/'evidence'
if not sys.argv[2]:
    # Summary arithmetic only. Never treat this as a raw-sample replay.
    with (here/'boots.csv').open() as f:
        table = list(csv.DictReader(f))
    require([row['boot'] for row in table] == list(jobs(True)), 'missing or reordered rows')
    rows = {}
    for row in table:
        key = row.pop('boot')
        require(row['status'] in ('ok','REJECTED'), 'unknown boot status')
        rows[key] = {k:int(v) if v and k not in ('status','serial') else v for k,v in row.items()}
    bad = [k for k,v in rows.items() if v['status']=='REJECTED']
    require(bad == ['chain-02-K6'], 'changed rejection set')
    print('Summary arithmetic only. Supply the private archive to replay raw samples.')
    report(rows, bad, True, None)
    sys.exit(0)

archive = Path(sys.argv[2])
require(sha(archive) == (here/'tcg.sha256').read_text().split()[0], 'archive digest')
unpack(archive, data)
results, errors = replay(data/'run', tcg=True)
out = tmp/'boots.csv'
report(results, errors, True, out)
require(out.read_bytes() == (here/'boots.csv').read_bytes(), 'summary changed')

# Retain every exploration (including the non-triggering long workload).
for case in ('prep1', 'bigK4','bigK6','pilotK4','pilotK6','pairedK4','pairedK6'):
    rows, a, _ = inspect(data/case, True)
    print(case, 'n', len(rows), 'redirects incl. warmup', a['nest_escape'])
require(errors == ['chain-02-K6'] and
        'MP-BIOS bug: 8254 timer not connected to IO-APIC' in
        (data/'run'/errors[0]/'serial.log').read_text(), 'changed rejection set')
try:
    check(data/'run/chain-01-K6')
except ValueError as exc:
    require('accelerator' in str(exc), 'unexpected rejection reason')
else:
    raise ValueError('TCG entered KVM path')
print('TCG evidence reproduced, including the rejected boot. No KVM qualification.')
