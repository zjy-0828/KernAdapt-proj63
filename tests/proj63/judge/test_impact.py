# SPDX-License-Identifier: MIT
"""Synthetic checks for paired trade-offs and archive drift. AI-assisted."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from coop import same_tables
from impact import WAIT, BACKGROUND, LOCAL, paired_effect, summarize


VIEW = ('chain', 'K0/K2', WAIT, BACKGROUND)


def rows():
    # The order of the two series is deliberately different. Mitigation helps
    # the first six waits; the companion worsens in blocks 3..8 (four overlap).
    for metric in (WAIT, BACKGROUND):
        order = range(1, 13) if metric == WAIT else range(12, 0, -1)
        for i in order:
            win = i <= 6 if metric == WAIT else not (3 <= i <= 8)
            yield dict(scene='chain', pair='K0/K2', metric=metric, block=i,
                       qualified='1', unit='lower_pct', benchmark=100,
                       treatment=90 if win else 110, change=10 if win else -10)


def result(data):
    (item,) = summarize(data, [VIEW])
    return item[1]


class Tradeoffs(unittest.TestCase):
    def test_match_blocks_not_row_positions(self):
        self.assertEqual(result(rows()), (0, 0, (6, 4)))
        data = list(rows())
        data[0].update(treatment=100, change=0)
        self.assertEqual(result(data)[2], (5, 4))

    def test_ineligible_is_not_zero_or_a_win(self):
        data = list(rows())
        data[0]['qualified'] = '0'
        with self.assertRaisesRegex(ValueError, 'eligibility'):
            result(data)
        for row in data[:12]:
            row['qualified'] = '0'
        self.assertEqual(result(data), (None, 0, None))

    def test_missing_duplicate_or_wrong_arm(self):
        data = list(rows())
        for bad in (data[1:], data + [data[3]], data[1:] + [data[0] | dict(pair='K0/K4')]):
            with self.assertRaises(ValueError):
                result(bad)

    def test_rate_and_percentage_points(self):
        rate = next(rows()) | dict(metric='m.ordinary_rate', qualified='', unit='higher_pct',
                                  benchmark=80, treatment=100, change=25)
        self.assertEqual(paired_effect(rate), 25)
        local = rate | dict(metric=LOCAL, unit='pp', change=20)
        self.assertEqual(paired_effect(local), 20)
        for edit in (dict(benchmark=0), dict(treatment='nan'), dict(unit='lower_pct'),
                     dict(change=-25), dict(qualified='1')):
            with self.assertRaises(ValueError):
                paired_effect(rate | edit)

    def test_regenerated_reports_must_match(self):
        with TemporaryDirectory() as temp:
            a, b = (Path(temp) / name for name in ('published', 'replayed'))
            for directory in (a, b):
                directory.mkdir()
                (directory / 'pairs.csv').write_bytes(b'a')
            same_tables(a, b)
            (b / 'pairs.csv').write_bytes(b'b')
            with self.assertRaisesRegex(ValueError, 'disagrees'):
                same_tables(a, b)
            (b / 'unexpected.csv').touch()
            with self.assertRaisesRegex(ValueError, 'table set'):
                same_tables(a, b)


if __name__ == '__main__':
    unittest.main()
