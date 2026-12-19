#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Continue the 2026-12-18 holdout only. One fixed split, two real host clocks.

Do not modify the registered controller. Only closed cycles are copied from
the interrupted snapshot. Never submit an earlier job for another boot.
"""
import argparse
import shutil
import time
from pathlib import Path
from control import Controller, ROOT, SETUPS, lane, read, require, sha, write

CUT = 77
E = ROOT / 'evidence/proj63/2026-12-18-kernadapt-cooperation'
REG = E / 'registration/control'
ORIGINAL = 'd0fa3673824e5413faf99c0d8c206fd79e576885c55a5bc5536909dcf1b261d7'
FILES = ('plan.json', 'plan.sha256', 'training.json')
REJECT = dict(key='rejection', order='B', name='residual')


def binding(root):
    return dict(parent=sha(root/'plan.json'), first=CUT+1, prefix=sha(root/'summary.json'),
                driver=sha(Path(__file__)), interruption=sha(E/'wip/SHA256SUMS'))


def parent(root):
    require(sha(root/'plan.json') == ORIGINAL and
            all(sha(REG/k) == sha(root/k) for k in FILES), 'different original plan')
    old = Controller(root, True)
    require(old.plan['names'] == list(SETUPS) and len(old.plan['batches']) == 98,
            'unexpected workload matrix')
    return old


def segment(ctl, initial):
    cases = ctl.plan['batches']
    if initial:
        ctl.cycle(REJECT, True)
    for i, case in enumerate(cases[:CUT] if initial else cases[CUT:], 1 if initial else CUT+1):
        if not ctl.replay:
            print(i, 'of 98', case['key'], case['order'], flush=True)
        ctl.cycle(case)
    paths = {p.parent for p in ctl.root.rglob('identity.json')
             if p.relative_to(ctl.root).parts[0] != 'resumed'}
    require(paths == ctl.paths and len(paths) == (388 if initial else 105),
            'wrong segment membership')
    ctl.audit(ctl.root/'summary.json', ctl.memo)
    print('Verified', len(paths), 'boots in', ctl.root.name, flush=True)


def prepare(source, root):
    old = parent(source)
    cases = old.plan['batches']
    interrupted = source/cases[CUT]['key']
    require(cases[CUT]['key'] == 'long-read/blocks/10' and cases[CUT]['order'] == 'ACB'
            and (interrupted/'committed.json').is_file()
            and (interrupted/'observe/measurement.json').is_file()
            and (interrupted/'A/boot/identity.json').is_file()
            and not (interrupted/'A/boot/result.json').exists()
            and not any((source/c['key']).exists() for c in cases[CUT+1:])
            and len(list(source.rglob('closed.json'))) == CUT+1, 'unexpected stop point')
    require(not root.exists(), 'choose a fresh destination')
    root.mkdir()
    for k in FILES:
        shutil.copyfile(source/k, root/k)
    for c in [REJECT, *cases[:CUT]]:
        k = c['key']
        shutil.copytree(source/k, root/k)
    old = parent(root)
    old.cycle(REJECT, True)
    for case in cases[:CUT]:
        old.cycle(case)
    write(root/'summary.json', old.memo)
    new = root/'resumed'
    new.mkdir()
    shutil.copyfile(root/'training.json', new/'training.json')
    host = sha(Path('/proc/sys/kernel/random/boot_id'))
    require(host != old.plan['host'], 'this split is only for a host restart')
    plan = dict(old.plan, host=host, ts=time.monotonic_ns(), utc=time.time_ns(),
                continuation=binding(root))
    write(new/'plan.json', plan)
    (new/'plan.sha256').write_text(sha(new/'plan.json')+'  plan.json\n')
    child(old, False)
    print('Prepared 21 remaining batches', sha(new/'plan.json'))


def child(old, replay):
    root = old.root
    new = Controller(root/'resumed', replay)
    p = new.plan
    require(p['host'] != old.plan['host'] and p['utc'] > old.plan['utc']
            and p == dict(old.plan, host=p['host'], ts=p['ts'], utc=p['utc'],
                          continuation=binding(root)), 'invalid continuation')
    return new


def run(root, replay=True):
    old = parent(root)
    segment(old, True)
    new = child(old, replay)
    require(all(sha(E/'registration/resumed'/k) == sha(new.root/k) for k in FILES),
            'missing continuation registration')
    segment(new, False)
    require(old.serial.isdisjoint(new.serial) and not old.memo.keys() & new.memo.keys(),
            'reused boot or batch')
    require(len(old.memo)+len(new.memo) == 99, 'incomplete holdout')
    return old, new


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=('prepare','run','replay'))
    p.add_argument('root', type=Path)
    p.add_argument('--source', type=Path)
    arg = p.parse_args()
    if arg.action == 'prepare':
        require(arg.source is not None, 'provide the original interrupted snapshot')
        prepare(arg.source, arg.root)
    elif arg.action == 'run':
        with lane():
            run(arg.root, False)
    else:
        run(arg.root)
