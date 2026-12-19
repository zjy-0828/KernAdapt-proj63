# SPDX-License-Identifier: MIT
"""Cross-check the two retained latency exports after from_git.py and fixed.py (AI-assisted).

The older replays verify each archive, per-request dependencies and statistics.
Here we check ordering within a guest, pairing labels and duplicated evidence.
"""
import csv
import gzip
from hashlib import sha256
from itertools import groupby
import json
from operator import itemgetter
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3] / 'evidence/proj63/2026-12-16-latency/acceptance'
KEY = itemgetter('study', 'stage', 'boot', 'id', 'loops')
HEADER = ('study stage boot id loops seq warmup attempt got wait_ns hpid hcpu aftercpu '
          'obj lpid0 lobj0 lpid1 lobj1 xpid xobj xtry xgot l0_end l1_end').split()
WARM, MEASURED = 256, 1024


def serial_index(path):
    guests, cases = {}, set()
    with gzip.open(path, 'rt', encoding='utf-8') as lines:
        for record in map(json.loads, lines):
            boot = record['study'], record['stage'], record['boot']
            log = record['serial']
            flags = re.findall(r'P63BEGIN n=1024 u=10000 warm=256 .*? pi=(\d+)\s*$', log, re.M)
            if boot in guests or flags != ['00000' if boot[-1].endswith('-N') else '11111']:
                raise ValueError(f'{boot}: duplicate guest or wrong PI configuration')
            guests[boot] = sha256(log.encode()).digest()
            for case in re.findall(r'P63DONE id=(\d+) loops=(\d+) rows=\d+', log):
                if boot + case in cases:
                    raise ValueError(f'{boot + case}: duplicate P63DONE')
                cases.add(boot + case)
    return guests, cases


def check_rows(key, rows):
    """One case in one boot. Compare every field, including warm-ups, across copies."""
    digest = sha256()
    has_x = int(key[3]) in (2, 3, 18)
    two_readers = int(key[3]) in (9, 12, 17, 20)
    previous = 0
    lock = None
    count = 0
    for row in rows:
        if len(row) != len(HEADER) or None in row.values() or row['seq'] != str(count):
            raise ValueError(f'{key}: invalid row {count}')
        objects = row['obj'], row['lobj0']
        if lock is not None and lock != objects:
            raise ValueError(f'{key}: lock changed at {count}')
        lock = objects
        if not two_readers and (row['lpid1'], row['lobj1'], row['l1_end']) != ('0',) * 3:
            raise ValueError(f'{key}: unexpected second reader at {count}')
        if not has_x and (row['xpid'], row['xobj'], row['xtry'], row['xgot']) != ('0',) * 4:
            raise ValueError(f'{key}: unexpected X at {count}')
        start = int(row['xtry'] if has_x else row['attempt'])
        if start <= previous:
            raise ValueError(f'{key}: repeated or out-of-order request at {count}')
        previous = max(int(row['got']), int(row['xgot']))
        # Each row has a fixed number of ASCII fields. Escape the separator by rejection.
        encoded = '\0'.join(row.values())
        if encoded.count('\0') != len(HEADER) - 1:
            raise ValueError(f'{key}: unexpected NUL at {count}')
        digest.update(encoded.encode())
        digest.update(b'\0')
        count += 1
    if count != WARM + MEASURED:
        raise ValueError(f'{key}: expected {WARM + MEASURED} rows, got {count}')
    return digest.digest()


def read_bundle(path):
    guests, cases = serial_index(path / 'serial.jsonl.gz')
    cells = {}
    with gzip.open(path / 'requests.csv.gz', 'rt', encoding='ascii', newline='') as data:
        reader = csv.DictReader(data)
        if reader.fieldnames != HEADER:
            raise ValueError(f'{path}: request schema')
        for key, rows in groupby(reader, KEY):
            if key not in cases or key in cells:
                raise ValueError(f'{key}: missing P63DONE or duplicate cell')
            cells[key] = check_rows(key, rows)
    if {key[:3] for key in cells} != guests.keys():
        raise ValueError(f'{path}: unaccounted guest')
    return guests, cells


def check_labels(cells, pairs):
    for row in pairs:
        for arm in (row['base'], row['test']):
            for n in range(1, 13):
                key = row['study'], 'run', f'{n:02}-{arm}', row['id'], row['loops']
                if key not in cells:
                    raise ValueError(f'{key}: mismatched study, load or arm in six-paired.csv')


def combine(left, right, expected):
    if left.keys() & right.keys() != expected:
        raise ValueError('unexpected archive overlap')
    for key in expected:
        if left[key] != right[key]:
            raise ValueError(f'{key}: the two exports disagree')
    return left | right


def main():
    # Run the two frozen implementations unchanged. Additional checks below
    # assume their per-request, timing, arm and manifest checks succeeded.
    review = Path(__file__).resolve().parents[1] / 'latency16/review'
    frozen = ROOT.parents[1] / '2026-12-18-kernadapt-cooperation/freeze/six-replay.txt'
    cmd = [sys.executable, '-B', '-S', '-X', 'utf8']
    six_text = subprocess.check_output([*cmd, review / 'from_git.py'])
    if six_text != frozen.read_bytes():
        raise ValueError('six-case replay differs from the frozen output')
    print(six_text.decode('utf-8'), end='', flush=True)
    subprocess.run([*cmd, review / 'fixed.py'], check=True)

    first, six = read_bundle(ROOT / 'portable')
    second, fixed = read_bundle(ROOT / 'fixed')
    with (ROOT / 'six/six-paired.csv').open(encoding='utf-8', newline='') as data:
        check_labels(six, csv.DictReader(data))
    shared = {('stress', stage, f'{n:02}-{arm}') for stage, size in [('screen', 2), ('run', 12)]
              for n in range(1, size + 1) for arm in 'NF'}
    guests = combine(first, second, shared)
    overlap = {boot + (i, '4800000') for boot in shared for i in ('1', '2', '12')}
    cells = combine(six, fixed, overlap)
    if len(guests) != 210 or len(set(guests.values())) != 210 or len(cells) != 980:
        raise ValueError('missing, extra or reused guest evidence')
    formal = sum(k[1] == 'run' for k in cells)
    print(f'Overlap confirmed: {len(shared)} boots, {len(overlap)} case/boot cells, '
          f'{len(overlap) * (WARM + MEASURED):,} requests counted only once.')
    print(f'Unique: {len(guests)} boots, {len(cells)} cells, {len(cells) * (WARM + MEASURED):,} requests. '
          f'{formal * MEASURED:,} exclude screening and warm-ups.')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, OSError, csv.Error, subprocess.CalledProcessError) as exc:
        sys.exit(f'Latency cross-check failed: {exc}')
