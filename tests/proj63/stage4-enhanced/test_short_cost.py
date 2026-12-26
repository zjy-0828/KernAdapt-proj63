# SPDX-License-Identifier: MIT
"""Synthetic serial checks. No kernel is built or booted by these tests."""
import unittest
from short_cost import inspect, work


def synthetic():
    lines = ['clocksource: Switched to clocksource kvm-clock',
             'KAX BEGIN 2 12 32 4096 950000 1000000',
             'KAX ROLE 0 80 1 10', 'KAX ROLE 1 81 2 15', 'KAX ROLE 2 82 3 80']
    lines.extend(f'KAX BASE {i} 3200' for i in range(12))
    order = '01011001100110'
    for op in range(2):
        for b, api in enumerate(order):
            lines.append(f'KAX SOLO {op} {b} {api} 8192 4096')
    stamp = 500
    for nr in (1, 2):
        for n in (512, 4096, 32768):
            for b, api in enumerate(order):
                for i in range(32):
                    delay = 5000 if b < 2 else 200 + i
                    row = [nr, n, b, api, i, stamp, stamp + delay, 100, i % 3, i % nr, 19]
                    for j in range(nr):
                        row += [stamp - 5, stamp + 5, stamp + 10, work(2*i + 1 + j, n)]
                    if nr == 1:
                        row += [0] * 4
                    lines.append('KAX X ' + ' '.join(map(str, row)))
                    stamp += 6000
    return ('\n'.join(lines + ['KAX PASS', 'GUEST_DONE']) + '\n').encode()


class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = synthetic()

    def test_valid_distribution_excludes_warmups(self):
        out = inspect(self.data)
        self.assertEqual(len(out['solo']), 4)
        self.assertEqual(len(out['donation_handoff']), 12)
        for cell in out['donation_handoff']:
            self.assertEqual((cell['wait_p50_ns'], cell['wait_p99_ns']), (215, 231))
            self.assertEqual(cell['writer_cpu']['mean_ns'], 100)
            self.assertEqual(cell['zero_switch_count'], 66)
            self.assertEqual(cell['one_switch_count'], 66)
            self.assertEqual(cell['multiple_switch_count'], 60)
            self.assertEqual(cell['first_witness_counts'],
                             [192] if cell['readers'] == 1 else [96, 96])

    def test_corruption(self):
        for old, new in ((b'KAX PASS', b''), (b'GUEST_DONE', b'WARNING: x\nGUEST_DONE'),
                         (b'KAX BASE 0 3200', b'KAX BASE 0 3200\nKAX BASE 0 3200'),
                         (b'KAX X 1 512 2 0', b'KAX X 1 512 2 1'),
                         (b'KAX BEGIN 2', b'KAX BEGIN 1'),
                         (b'100 0 0 19 495', b'100 0 1 19 495'),
                         (b'100 0 0 19 495', b'100 0 0 89 495'),
                         (b'19 495 505', b'19 500 505'),
                         (b'19 495 505', b'19 495 500'),
                         (b'505 510 ', b'505 510 9'),
                         (b'KAX ROLE 1 81', b'KAX ROLE 1 80')):
            with self.subTest(old=old, new=new):
                self.assertIn(old, self.data)
                with self.assertRaises(ValueError):
                    inspect(self.data.replace(old, new, 1))


if __name__ == '__main__':
    unittest.main()
