#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay the continuous control study in isolation. No guest or Git access."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
ROOT = LAB.parents[2]
EVIDENCE = ROOT / 'evidence/proj63/2026-12-20-control'
DOCUMENT = ROOT / 'docs/proj63/kernadapt-cooperation/continuous-tables.md'
sys.path.insert(0, str(LAB))

import archive
import clock_domains
import pack_data
from receipt import require
from stats import out_csv
from tables import render


def run(script, *args):
    subprocess.run([sys.executable, '-B', '-S', str(script), *args], cwd=ROOT, check=True)


def derive(control, output):
    """Regenerate each registered arm from raw guest output, then audit the tables."""
    output.mkdir()
    run(HERE / 'check_identity.py', control, EVIDENCE)
    tables = output / 'tables'
    run(LAB / 'control_stats.py', control, tables)
    run(HERE / 'check_tables.py', control, tables)
    auxiliary(control, output)


def auxiliary(control, output):
    with tempfile.TemporaryDirectory() as tmp:
        # The selector needs only the pilot summary bound by the registered plan.
        pilot = Path(tmp)
        shutil.copyfile(archive.SOURCE / 'qualification/pilot.json', pilot / 'summary.json')
        run(LAB / 'verify_decisions.py', control, pilot, output / 'choices.csv')
    run(LAB / 'recovery.py', control, output / 'recovery.json')
    clocks = clock_domains.analyze([], control)
    windows = [x for x in clocks if x['window_ns']]
    require(len(clocks) == 490 and len(windows) == 70, 'missing guest clock records')
    out_csv(output / 'clocks.csv', clocks, clock_domains.FIELDS)
    out_csv(output / 'domains.csv', clock_domains.review(clocks), ['scene','phase','arm','n'])
    print(len(clocks), 'guest clocks,', len(windows), 'stream windows, host spans below window:',
          sum(x['mono_below_guest'] for x in windows), 'monotonic,',
          sum(x['calendar_below_guest'] for x in windows), 'calendar')


def compare(got, expected):
    def files(root):
        return {p.relative_to(root): archive.sha(p) for p in root.rglob('*') if p.is_file()}
    left, right = files(got), files(expected)
    changed = [str(k) for k in sorted(left.keys() | right.keys()) if left.get(k) != right.get(k)]
    require(not changed, 'derived output mismatch: ' + ', '.join(changed))
    print(len(left), 'derived files reproduced exactly')


def main():
    archive.manifest(EVIDENCE)
    with tempfile.TemporaryDirectory(prefix='ka-continuous-') as tmp:
        work = Path(tmp)
        pack_data.restore(EVIDENCE / 'held', work / 'unpacked')
        results = work / 'results'
        derive(work / 'unpacked/control', results)
        compare(results, EVIDENCE / 'results')
        require(render(results).encode('utf-8') == DOCUMENT.read_bytes(), 'published tables differ')
    print('PASS: 98 continuous batches and the separate rejection check, including published tables.')


if __name__ == '__main__':
    main()
