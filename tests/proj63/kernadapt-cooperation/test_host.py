#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Standalone parser and topology tests. No performance samples or KVM calls."""
import tempfile
from pathlib import Path
import unittest
from preflight import choose
from perf_guest import counters, EVENTS, order


class TestHost(unittest.TestCase):
    def test_smt_and_numa(self):
        topo=[dict(cpu=i,siblings=str(i//2),node=i//16) for i in range(32)]
        self.assertEqual(choose(topo),(0,[2,4,6,8,10,12]))
        with self.assertRaises(ValueError):
            choose(topo,0,[1,2,4,6,8,10])
        with self.assertRaises(ValueError):
            choose(topo[5:20])
        self.assertEqual(choose(topo,0,[2,4,6,8,10,18]),(0,[2,4,6,8,10,18]))

    def test_units(self):
        with tempfile.TemporaryDirectory() as td:
            path=Path(td)/'unit.csv'
            text=''.join(f'1000;;{key};230000;100.00;;\n' for key in EVENTS)
            path.write_text(text)
            self.assertEqual(len(counters(path)),4)
            for bad in ('<not counted>', '0', '<not supported>'):
                path.write_text(text.replace('1000;',bad+';',1))
                with self.assertRaises(ValueError):
                    counters(path)
            for bad in (text+text, text.replace('100.00','94.99'),text.replace(':G',':H')):
                path.write_text(bad)
                with self.assertRaises(ValueError):
                    counters(path)

    def test_cross(self):
        arms=[x[1] for x in order('quiet',12)]
        self.assertEqual(arms,['K1','K3','K3','K1']*6)


if __name__=='__main__':
    unittest.main()
