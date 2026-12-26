#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Offline review of the competition snapshot. Does not replay the full boot archives."""
import csv
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / 'tests/proj63/kernadapt-cooperation'
PAGES = ROOT / 'docs/proj63/kernadapt-cooperation'
E = ROOT / 'evidence/proj63'
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', LC_ALL='C.UTF-8')

def run(*args):
    subprocess.run(args, check=True, cwd=ROOT, env=ENV)

def py(*args):
    run(sys.executable, '-IB', *args)

def checksum():
    count = 0
    links = 0
    executable = 0
    with (ROOT/'docs/compact.sha256').open(encoding='utf8') as manifest:
        for line in manifest:
            want,name = line.rstrip('\n').split('  ',1)
            p = ROOT/name
            if not p.resolve().is_relative_to(ROOT) or not p.is_file():
                raise SystemExit('Missing or non-local input: '+name)
            data = os.fsencode(os.readlink(p)) if p.is_symlink() else p.read_bytes()
            # Only the root README and Makefile may receive CRLF on a Windows checkout.
            # Git attributes under each subtree preserve all frozen evidence bytes.
            if name in {'README.md', 'Makefile'}:
                if b'\n' not in data.replace(b'\r\n', b''):
                    data = data.replace(b'\r\n', b'\n')
            if sha256(data).hexdigest()!=want:
                raise SystemExit('Hash mismatch: '+name)
            links += int(p.is_symlink())
            executable += int(not p.is_symlink() and bool(p.stat().st_mode & 0o111))
            count += 1
    if links != 14 or executable != 166:
        raise SystemExit('File modes changed. Extract under Linux/WSL with symlinks and executable bits preserved.')
    print('Checked',count,'snapshot files',flush=True)

def tables():
    with tempfile.TemporaryDirectory() as temp:
        out = Path(temp)/'tables'
        run(sys.executable,'-B','-S',LAB/'review_tables.py',out)
        def files(p):
            return {f.name:f.read_bytes() for f in p.iterdir() if f.is_file()}
        if files(out)!=files(PAGES/'tables'):
            raise SystemExit('Workload page drift')
    sys.path.insert(0,str(LAB/'continuous'))
    from tables import render
    results = E/'2026-12-20-control/results'
    if render(results).encode() != (PAGES/'continuous-tables.md').read_bytes():
        raise SystemExit('Continuous report drift')
    with (results/'tables/cycles.csv').open(encoding='utf8') as f:
        if len(list(csv.DictReader(f)))!=98:
            raise SystemExit('Expected 98 cycles')
    print('Published workload pages and 98-cycle report match the archived tables.')

def main():
    checksum()
    py('tests/regression/links.py')
    py('tests/verify_results.py')
    run('sha256sum', '--strict', '--quiet', '-c', 'evidence/log/SHA256SUMS')
    py('scripts/review_release.py')
    py('tests/regression/test_review_release.py')
    py('tests/proj63/latency16/review/from_git.py')
    py('evidence/proj63/arm64-kunpeng/verify.py','--all')
    py('evidence/proj63/2026-12-26-stage4/verify.py')
    py('kernel/patches/stage3/prepare.py','--input','review')
    run(sys.executable,'-B','-S','tests/proj63/judge/pi.py')
    run('make','test-proj63-judge')
    tables()
    print('Compact review passed. Full raw replay and Git provenance require the full checkout.')

if __name__=='__main__':
    main()
