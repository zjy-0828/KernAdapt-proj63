"""Replay the two prechange guests, every formal attempt and the detach controls.

Usage: python3 history.py PATH_TO_EXTRACTED_RAW
The stage-one inspect() routine and the original seven-case oracle supply the verdicts.
"""
from collections import Counter
from pathlib import Path
import json
import sys

repo = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(repo / 'tests/proj63/route-stage1'))
from audit import check, digest, inspect

raw = Path(sys.argv[1])
def frozen(folder):
    manifest = folder / 'freeze.json'
    check(digest(manifest) == (folder / 'freeze.sha256').read_text().strip(), 'freeze identity')
    return json.loads(manifest.read_text())

latest = frozen(raw / 'formal-03')
for arm in ('native', 'pi'):
    row = inspect(raw / 'baseline' / arm, arm, 'trace', dict(latest, interruptible='old'))[0]
    absent = [e for e in row['joined'] if not e['observed']]
    check(len(absent) == 3, 'missing original interruptible scopes')
    print(f'baseline/{arm}: 7 cases, {len(absent)} absent interruptible waits')

for batch in ('formal-01', 'formal-02', 'formal-03', 'lifecycle-03'):
    folder = raw / batch
    manifest = frozen(folder)
    plan = manifest['plans']
    names = [x['stem'] for x in plan]
    check(len(set(names)) == len(names) and set(names) == {p.parent.name for p in folder.glob('*/serial.txt')}, 'plan coverage')
    check(len({digest(folder / name / 'serial.txt') for name in names}) == len(names), 'repeated serial')
    if batch == 'lifecycle-03':
        check(Counter((x['arm'], x['build']) for x in plan) ==
              Counter({(a, b): 4 for a in ('pi', 'native') for b in ('old', 'tracing')}), 'detach cells')
    else:
        check(Counter((x['arm'], x['mode']) for x in plan) ==
              Counter({(a, m): 2 for a in ('pi', 'native') for m in ('off', 'on', 'trace')}), 'matrix cells')
    failures = {}
    for x in plan:
        boot = folder / x['stem']
        meta = json.loads((boot / 'boot.json').read_text())
        if batch == 'lifecycle-03':
            identity, mode = dict(manifest, interruptible=x['build']), 'on'
            initrd = manifest['rootfs'][x['build']]
        else:
            identity, mode, initrd = manifest, x['mode'], manifest['initrd_sha']
        check(meta['initrd_sha'] == initrd, 'rootfs identity')
        try:
            inspect(boot, x['arm'], mode, identity)
        except ValueError as exc:
            failures[x['stem']] = str(exc)
    print(f'{batch}: {len(plan)-len(failures)}/{len(plan)}; {failures}')
    expected = {'formal-01': {'08-native-trace'}, 'formal-02': {'04-pi-on','06-pi-trace'}}.get(batch, set())
    check(set(failures) == expected, 'unexpected change in recorded outcomes')
