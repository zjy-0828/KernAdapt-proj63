# SPDX-License-Identifier: MIT
"""Replay only the eight closed LockCoop studies. AI-assisted review tooling.

Use the project's two independent implementations and the registered order.
Never execute unpacked files. This deliberately has no path to the live runner,
the unfinished holdout, or the release acceptance commands.
"""
import filecmp
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from impact import show

ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / 'tests/proj63/kernadapt-cooperation'
STUDY = ROOT / 'evidence/proj63/2026-12-18-kernadapt-cooperation'
SCENES = ('chain', 'quiet', 'periodic', 'hot', 'r8-ext', 'r9-ext', 'r8-fifo', 'r9-fifo')


def same_file(reference, actual):
    if not filecmp.cmp(reference, actual, shallow=False):
        raise ValueError(f'replay disagrees with {reference}')


def same_tables(reference, actual):
    names = {p.name for p in reference.iterdir()}
    if not names or names != {p.name for p in actual.iterdir()}:
        raise ValueError(f'unexpected table set for {reference}')
    for name in sorted(names):
        same_file(reference / name, actual / name)


def check_qualification(folder):
    # This directory has its own manifest. Its order differs from the release manifest.
    files = ('boots.tar.xz', 'diagnostic.json', 'pilot.json', 'diag.config',
             'measure.config', 'off.config', 'loader.sha256')
    expected = [f'{sha256((folder / f).read_bytes()).hexdigest()}  {f}' for f in files]
    if sorted((folder / 'SHA256SUMS').read_text(encoding='ascii').splitlines()) != sorted(expected):
        raise ValueError('qualification archive or input digest mismatch')


def run(tool, *args):
    env = os.environ.copy()
    for key in ('KA_LAB', 'KA_CPUS', 'KA_MAIN_CPU', 'KA_REUSE', 'PYTHONPATH'):
        env.pop(key, None)
    subprocess.run([sys.executable, '-X', 'utf8', '-B', '-S', '-u', TOOLS / (tool + '.py'), *args],
                   cwd=ROOT, env=env, check=True)


def replay(tmp):
    print('Checking the 120 diagnostic and 40 pilot boots against the eight plans.', flush=True)
    q = tmp / 'qualified'
    check_qualification(STUDY / 'qualification')
    run('archive', 'unpack', STUDY / 'qualification/boots.tar.xz', q)
    run('custody', q, '--snapshot')
    run('witnesses', q / 'qa3', tmp / 'witness')
    same_tables(STUDY / 'witness', tmp / 'witness')
    run('pilot', q / 'pilotB', '--replay')
    run('recount', '--pilot', q / 'pilotB')

    studies = []
    for name in SCENES:
        # pack_data checks every part, the whole archive and the unpacked file set.
        run('pack_data', 'restore', STUDY / 'formal' / name, tmp / name)
        directory = tmp / name / ('formal-' + name)
        for f in ('plan.json', 'plan.sha256'):
            same_file(STUDY / 'registration' / name / f, directory / f)
        studies.append(directory)

    report = tmp / 'report'
    print('Replaying raw observations, then checking them with the independent parser.', flush=True)
    run('stats', report, '--all', *studies)
    run('recount', '--report', report, *studies)
    same_tables(STUDY / 'report', report)

    analyses = STUDY / 'analyses'
    for name in ('chain', 'quiet'):
        csv = name + '-order.csv'
        run('order_check', tmp / name / ('formal-' + name), tmp / csv)
        same_file(analyses / csv, tmp / csv)
    run('stream_order', tmp / 'stream-order', *studies[2:4])
    same_tables(analyses / 'stream-order', tmp / 'stream-order')
    run('reader_order', tmp / 'reader-order.csv', *studies[4:])
    same_file(analyses / 'reader-order.csv', tmp / 'reader-order.csv')
    show(report / 'differences.csv')
    print('LockCoop: 8 registered studies, 80 screening + 480 formal boots. '
          'Control holdout and release acceptance excluded.')


if __name__ == '__main__':
    try:
        with tempfile.TemporaryDirectory(prefix='proj63-judge-') as tmp:
            replay(Path(tmp))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f'LockCoop replay failed: {exc}')
