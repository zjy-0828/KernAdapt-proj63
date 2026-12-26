# SPDX-License-Identifier: MIT
"""Synthetic QMP and scheduler checks. No guest or host CPU changes."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('latency_run', Path(__file__).with_name('latency-run.py'))
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class AffinityTests(unittest.TestCase):
    def setUp(self):
        self.pins = {i: i * 2 for i in range(1, 7)}
        self.masks = {t: {0, 2, 4} for t in [10, 11, *self.pins]}
        self.commands, self.writes, self.receipt = [], [], {}
        self.paused = True
        self.new_worker = True
        self.drift = None
        self.mock(runner, 'tids', side_effect=lambda pid: set(self.masks))
        self.mock(runner.os, 'sched_getaffinity', side_effect=self.masks.__getitem__)
        self.mock(runner.os, 'sched_setaffinity', side_effect=self.assign)
        self.mock(runner.time, 'sleep')
        self.stat = self.mock(runner.os, 'fstat').return_value
        self.stat.st_size = 0
        self.comm = self.mock(Path, 'read_text', return_value='kvm-nx-lpage-re\n')

    def mock(self, obj, attr, **kwargs):
        patcher = patch.object(obj, attr, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def assign(self, t, mask):
        self.writes.append((t, mask))
        self.masks[t] = mask

    def cmd(self, name):
        self.commands.append(name)
        if name == 'cont':
            if self.new_worker:
                self.masks[12] = {8}
            if self.drift is not None:
                self.masks[self.drift] = {20}
        if name == 'query-status':
            return dict(running=not self.paused, status='paused' if self.paused else 'running')

    def fileno(self):
        return 123

    def prepare(self):
        runner.prepare_affinity(10, self, self.pins, 0, self, self.receipt)

    def live(self):
        runner.affinity(10, self.pins, 0, self.receipt)

    def test_initial_assignment_and_evidence(self):
        self.prepare()
        self.assertEqual(self.commands, ['cont', 'stop', 'query-status'])
        self.assertEqual(self.writes[-1], (12, {0}))
        self.assertEqual(self.receipt['setup_workers'][0]['before'], [8])
        self.assertEqual(self.receipt['setup_serial_bytes'], 0)
        self.live()
        samples = self.receipt['affinity_samples']
        self.assertEqual([s['phase'] for s in samples],
                         ['prelaunch', 'paused-before-measurement', 'live'])
        self.assertEqual(samples[-1]['masks'], {t: [self.pins.get(t, 0)] for t in self.masks})

    def test_serial_output_blocks_assignment(self):
        self.stat.st_size = 1
        with self.assertRaisesRegex(RuntimeError, 'serial output'):
            self.prepare()
        self.assertEqual(self.masks[12], {8})

    def test_missing_pause_blocks_assignment(self):
        self.paused = False
        with self.assertRaisesRegex(RuntimeError, 'pause missing'):
            self.prepare()
        self.assertEqual(self.masks[12], {8})

    def test_unexpected_new_worker_is_not_repaired(self):
        self.comm.return_value = 'other'
        with self.assertRaisesRegex(RuntimeError, 'unexpected setup'):
            self.prepare()
        self.assertEqual(self.masks[12], {8})

    def test_existing_helper_drift_is_not_repaired(self):
        self.drift = 11
        with self.assertRaisesRegex(RuntimeError, 'affinity changed'):
            self.prepare()
        self.assertEqual(self.masks[11], {20})

    def test_late_worker_fails_live_guard(self):
        self.new_worker = False
        self.prepare()
        self.masks[12] = {8}
        with self.assertRaisesRegex(RuntimeError, 'affinity changed'):
            self.live()
        self.assertEqual(self.masks[12], {8})

    def test_live_masks_must_be_exact_and_never_repaired(self):
        self.prepare()
        self.writes.clear()
        for t in self.masks:
            with self.subTest(tid=t):
                old = self.masks[t]
                self.masks[t] = old | {20}
                with self.assertRaisesRegex(RuntimeError, 'affinity changed'):
                    self.live()
                self.masks[t] = old
        self.assertFalse(self.writes)

    def test_lost_vcpu(self):
        self.prepare()
        del self.masks[1]
        with self.assertRaisesRegex(RuntimeError, 'lost vCPU'):
            self.live()


if __name__ == '__main__':
    unittest.main()
