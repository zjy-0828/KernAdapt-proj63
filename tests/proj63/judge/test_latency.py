# SPDX-License-Identifier: MIT
"""Synthetic rejection tests for the offline latency cross-check (AI-assisted)."""
import gzip
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from latency import HEADER, MEASURED, WARM, check_labels, check_rows, combine, serial_index


BOOT = ('stress', 'run', '01-N')
KEY = BOOT + ('1', '4800000')


def sample(n):
    r = dict.fromkeys(HEADER, '0')
    r.update(seq=str(n), warmup=str(int(n < WARM)), obj='11', lobj0='11',
             attempt=str(10 * n + 1), got=str(10 * n + 5))
    return r


class CrossCheck(unittest.TestCase):
    def test_bad_rows(self):
        for change, error in [
            (dict(attempt='1', got='5'), 'out-of-order'),
            (dict(obj='12', lobj0='12'), 'lock changed'),
            (dict(xpid='10'), 'unexpected X'),
            (dict(l1_end='23'), 'unexpected second reader'),
            (dict(seq='0'), 'invalid row'),
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, error):
                check_rows(KEY, [sample(0), sample(1) | change])
        with self.assertRaisesRegex(ValueError, 'expected .* rows'):
            check_rows(KEY, [sample(0)])

    def test_competitor_still_running(self):
        key = BOOT + ('2', '4800000')
        with self.assertRaisesRegex(ValueError, 'out-of-order'):
            check_rows(key, [sample(1) | dict(seq='0', xtry='7', xgot='20'),
                             sample(2) | dict(seq='1', xtry='19', xgot='30')])

    def test_duplicate_exports(self):
        rows = [sample(i) for i in range(WARM + MEASURED)]
        first = {KEY: check_rows(KEY, rows)}
        self.assertEqual(combine(first, first.copy(), {KEY}), first)
        rows[0]['got'] = '6'  # A warm-up change leaves the published P99 untouched.
        with self.assertRaisesRegex(ValueError, 'disagree'):
            combine(first, {KEY: check_rows(KEY, rows)}, {KEY})
        with self.assertRaisesRegex(ValueError, 'overlap'):
            combine(first, {}, {KEY})

    def test_pair_labels(self):
        cells = {('stress', 'run', f'{n:02}-{arm}', '1', '4800000')
                 for n in range(1, 13) for arm in 'NF'}
        pair = dict(study='stress', loops='4800000', id='1', base='N', test='F')
        check_labels(cells, [pair])
        for change in [dict(loops='1600000'), dict(study='extra'), dict(test='L')]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'mismatched'):
                check_labels(cells, [pair | change])

    def test_native_pi_flags(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / 'serial.jsonl.gz'
            with gzip.open(path, 'wt') as out:
                json.dump(dict(study='stress', stage='run', boot='01-N',
                               serial='P63BEGIN n=1024 u=10000 warm=256 mask=1 pi=11111\n'), out)
            with self.assertRaisesRegex(ValueError, 'configuration'):
                serial_index(path)


if __name__ == '__main__':
    unittest.main()
