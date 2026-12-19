# SPDX-License-Identifier: MIT
"""Mutation tests for the archived PI witnesses. AI-assisted."""
import re
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import pi


class PIReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enabled = (pi.CHECKS / 'selected-core.config').read_text(encoding='utf-8')
        cls.disabled = (pi.CHECKS / 'disabled.config').read_text(encoding='utf-8')
        cls.primary = pi.serial('selected-diag')
        cls.notify = pi.serial('notify-cancel')
        cls.off = pi.serial('release-off')

    def test_archived_guests(self):
        pi.verify('selected-diag', self.primary, self.enabled)
        pi.verify('notify-cancel', self.notify, self.enabled)
        pi.verify('release-off', self.off, self.disabled)

    def test_nonmatching_digest(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'serial').mkdir()
            path = Path('serial/selected-diag.log.gz')
            (root / path).write_bytes((pi.CHECKS / path).read_bytes())
            (root / 'selected-raw.sha256').write_text(
                '0' * 64 + '  raw/selected-diag/serial.log\n', encoding='ascii')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                pi.serial('selected-diag', root)

    def test_wrong_configuration(self):
        with self.assertRaisesRegex(ValueError, 'PI config'):
            pi.verify('release-off', self.off, self.enabled)
        with self.assertRaisesRegex(ValueError, 'BEGIN'):
            pi.verify('release-off', self.off.replace('pi=00000', 'pi=11111'), self.disabled)

    def test_false_positives_with_pass_lines_intact(self):
        # Bypass the digest deliberately. A re-hashed log must still obey the protocol.
        for before, after in [
            ('120,59,24,59,120', '120,59,24,120,120'),
            ('phase=4 donor=2 owner_prio=44', 'phase=4 donor=2 owner_prio=89'),
            ('bridge_prio=19 next=2', 'bridge_prio=44 next=2'),
            ('x_order=1 second_order=2', 'x_order=2 second_order=1'),
            ('phase=5 donor=1', 'phase=4 donor=2'),
            ('exclusive=1', 'exclusive=0'),
            ('anon_last=1', 'anon_last=0'),
            ('next_sleep=1', 'next_sleep=0'),
            ('pending=1 rc=-4', 'pending=1 rc=0'),
            ('drained=1', 'drained=0'),
            ('REL i=31 depth=1', 'REL i=31 depth=0'),
            ('REL i=1 depth=1', 'REL i=0 depth=1'),
            ('max_wait_ns=', 'max_wait_ns=9'),
            ('DONE id=27', 'DONE id=26'),
        ]:
            with self.subTest(before=before):
                self.assertIn(before, self.notify)
                with self.assertRaises(ValueError):
                    pi.verify('notify-cancel', self.notify.replace(before, after, 1), self.enabled)

    def test_impossible_release_order(self):
        log = re.sub(r'parked=\d+', 'parked=0', self.primary, count=1)
        with self.assertRaisesRegex(ValueError, 'release order'):
            pi.verify('selected-diag', log, self.enabled)

    def test_missing_or_repeated_event(self):
        witness = next(line for line in self.primary.splitlines(keepends=True)
                       if 'P63CHAIN edge case=1 phase=5 ' in line)
        for count in (0, 2):
            with self.subTest(count=count), self.assertRaisesRegex(ValueError, 'CHAIN'):
                pi.verify('selected-diag', self.primary.replace(witness, witness * count),
                          self.enabled)


if __name__ == '__main__':
    unittest.main()
