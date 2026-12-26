# SPDX-License-Identifier: MIT
"""Synthetic pressure logs only. Run with python3 -B -m unittest test_progress."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import progress


def fixture(arm, block=1, zero=None, batch=1):
    group = int(arm == 'G')
    mode = 3 if block <= 8 else 2
    arg = f'ka_pressure={mode + 4*group}'
    lines = [f'Command line: {arg}', f'Kernel command line: {arg}', f'R2ARM group={group}',
             f'KA_PRESSURE BEGIN {mode} 1 1 950000 1000000 ffffffff8199b6e0']
    start = 10000000 + group + 10*block + 1000*batch
    for scene in range(0 if mode == 3 else 4, 12):
        n, mixed, paced, slow = progress.SCENES[scene]
        end = start + (250000000 if scene < 4 else 2000000000)
        done = end + 100
        lines.append(f'KA_PRESSURE WINDOW {scene} {n} {mixed} {paced} {slow} {start} {end} {done}')
        for i in range(n + 3):
            reader = i < n
            j = i if reader else i-n
            pending = int((scene, i) == zero)
            req = start + i*10
            got = end if pending else req + 3
            if reader:
                cpu, fifo, prime = 1 + j%2, 30, start - 100
                retry = [0]*3
                total = progress.checksum(16384 if j == slow else 2048, j, 2-pending)
            else:
                cpu, fifo, prime = j+3, 60-j*10 if mixed else 50, 0
                retry = [done + (3-j)*10 + k for k in range(3)]
                total = progress.checksum(512, j, 1)
            row = [scene, i, 40+i, cpu, fifo, prime, 1-pending, 0, pending,
                   req, req, got, got+1, req, got, got-req, got-req, 0, *retry, total, 0]
            lines.append('KA_PRESSURE ROW ' + ' '.join(map(str, row)))
        start = done + 10000000
    return '\n'.join(lines + ['KA_PRESSURE END', 'GUEST_DONE', 'reboot: Restarting system', ''])


class ProgressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for arm in 'QG':
            (self.root/f'1-1-{arm}.log').write_text(fixture(arm))

    def cli(self, expected, *args):
        proc = subprocess.run([sys.executable, '-B', progress.__file__, self.root, *args],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, expected, proc.stderr or proc.stdout[:200])
        return json.loads(proc.stdout)

    def test_full_and_subset(self):
        for batch in range(1, 4):
            for block in range(1, 13):
                for arm in 'QG':
                    (self.root/f'{batch}-{block}-{arm}.log').write_text(
                        fixture(arm, block, batch=batch))
        for args, expected in [((), 384), (('--batches', '1'), 128),
                               (('--batches', '1', '--blocks', '1', '9'), 20)]:
            out = self.cli(0, *args)
            self.assertEqual(out['status'], 'PASS')
            self.assertEqual(out['scope'], 'subset' if args else 'full')
            for arm in out['arms'].values():
                self.assertEqual(arm['overall']['windows'], expected)
                self.assertEqual(arm['overall']['by_role']['W0']['max_window_p99_ns'], 3)
                self.assertEqual(arm['by_scene']['11']['readers']['minimum'], 1)

    def test_one_starved_actor_fails_either_arm(self):
        for arm, index, role in [('G', 0, 'R0'), ('Q', 2, 'W0'), ('G', 4, 'W2')]:
            path = self.root/f'1-1-{arm}.log'
            path.write_text(fixture(arm, zero=(0, index)))
            out = self.cli(1, '--batches', '1', '--blocks', '1', '--details')
            self.assertEqual(out['status'], 'FAIL')
            self.assertEqual([x['role'] for x in out['errors']], [role])
            self.assertEqual(out['arms'][arm]['overall']['by_role'][role]['zero'], 1)
            self.assertEqual(out['arms'][arm]['overall']['pending_windows'], 1)
            path.write_text(fixture(arm))

    def test_missing_duplicate_and_wrong_mode(self):
        self.assertEqual(self.cli(2)['status'], 'INVALID')
        self.cli(2, '--batches', '1', '1', '--blocks', '1')
        self.cli(2, '--batches', '1', '--blocks', '13')
        (self.root/'1-2-Q.log').write_text(fixture('Q'))
        with self.assertRaisesRegex(ValueError, 'duplicate window'):
            progress.audit(self.root, [1], [1, 2])
        with self.assertRaisesRegex(ValueError, 'boot mode'):
            progress.parse(fixture('G').encode(), 'G', 9)

    def test_corrupt_markers_and_windows(self):
        original = fixture('Q')
        for old, new in [('R2ARM group=0', 'R2ARM group=1'), ('BEGIN 3', 'BEGIN 2'),
                         ('ka_pressure=3', 'ka_pressure=7'), ('WINDOW 0 2', 'WINDOW 0 8'),
                         ('WINDOW 1', 'WINDOW 0'), ('GUEST_DONE', 'GUEST_DONE\nGUEST_DONE'),
                         ('KA_PRESSURE END', ''), ('ROW 0 0', 'ROW 0 1'),
                         ('GUEST_DONE', 'BUG: unexpected\nGUEST_DONE'),
                         ('GUEST_DONE', 'KA_PRESSURE FAIL\nGUEST_DONE')]:
            with self.subTest(old=old), self.assertRaises(ValueError):
                progress.parse(original.replace(old, new, 1).encode(), 'Q', 1)

    def test_corrupt_actor(self):
        for role, field, value in [(0, 2, 41), (0, 3, 2), (0, 4, 31), (0, 5, 0),
                                   (0, 6, 2), (0, 7, -1), (0, 8, 1), (0, 9, 0),
                                   (0, 11, 0), (0, 12, 0), (0, 14, 0), (0, 15, 4),
                                   (0, 16, 4), (0, 18, 1), (2, 18, 0), (2, 21, 0)]:
            lines = fixture('Q').splitlines()
            parts = lines[5+role].split()
            parts[2+field] = str(value)
            lines[5+role] = ' '.join(parts)
            with self.subTest(role=role, field=field), self.assertRaises(ValueError):
                progress.parse('\n'.join(lines).encode(), 'Q', 1)


if __name__ == '__main__':
    unittest.main()
