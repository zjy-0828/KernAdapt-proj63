# SPDX-License-Identifier: MIT
import unittest
from bypass import verify


class BypassTest(unittest.TestCase):
    def test_order(self):
        lines = []
        for t in range(128):
            pair = '0201' if t % 4 >= 2 else '0102'
            lines.append(f'BYPASS {t} {t%2} {pair*8}00{pair}')
        lines += ['BYPASS PASS 128 16', 'GUEST_DONE']
        log = '\n'.join(lines).encode()
        self.assertEqual(verify(log)['grants'], 2432)
        for bad in (log.replace(b'000102\n', b'010200\n', 1),
                    log.replace(b'128 16', b'128 17'),
                    log.replace(b'BYPASS 8 ', b'BYPASS 9 '),
                    log + b'\nBUG: panic', log[:-1]):
            with self.assertRaises(ValueError):
                verify(bad)
