# SPDX-License-Identifier: MIT
"""Check every ordered grant, including the two after the forced handoff."""
import hashlib
import json
from pathlib import Path
import re
import sys


def verify(raw):
    lines = [re.sub(r'^\[\s*[0-9]+\.[0-9]+\]\s*', '', line)
             for line in raw.decode('utf-8').splitlines()]
    if (lines.count('GUEST_DONE') != 1 or
            any(re.search(r'BUG:|WARNING:|Call Trace:|Oops:|Kernel panic|KCSAN:|KASAN:', l)
                for l in lines)):
        raise ValueError('incomplete guest or kernel diagnostic')
    expected = []
    for trial in range(128):
        first = 1 + ((trial >> 1) & 1)
        pair = [first, 3-first]
        sequence = bytes(pair * 8 + [0] + pair)
        expected.append(f'BYPASS {trial} {trial & 1} {sequence.hex()}')
    expected.extend(['BYPASS PASS 128 16', 'GUEST_DONE'])
    if [l for l in lines if 'BYPASS' in l or l.startswith('GUEST_')] != expected:
        raise ValueError('invalid order, counter threshold, trial count or completion')
    return dict(status='PASS', trials=128, cap=16, grants=128*19, read_heads=64,
                write_heads=64, serial_sha256=hashlib.sha256(raw).hexdigest())


if __name__ == '__main__':
    print(json.dumps(verify(Path(sys.argv[1]).read_bytes()), indent=2))
