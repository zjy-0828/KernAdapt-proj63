# SPDX-License-Identifier: MIT
"""Run against the private, patched tree, without kernel privileges."""
from collections import Counter
from pathlib import Path
import subprocess
import tempfile
import unittest

import handoff as h


class HandoffTests(unittest.TestCase):
    def test_design(self):
        jobs = h.jobs(True)
        self.assertEqual(len(jobs), 46)
        for i in range(1, 13):
            pair = [x for x in jobs if x in (f'chain-{i:02}-K4', f'chain-{i:02}-K6')]
            self.assertEqual([jobs[x]['mode'] for x in pair], ['K4','K6'] if i%2 else ['K6','K4'])
            self.assertEqual(jobs[pair[0]]['params'], jobs[pair[1]]['params'])
        self.assertIn('ka.work=27200000', h.jobs(False)['chain-01-K6']['params'])

    def test_counts(self):
        h.check_routes('K6', Counter(nest_dsq=2, nest_escape=6), 8)
        h.check_routes('K4Q', Counter(nest_dsq=2, nest_default=6), 8)
        for mode in ('K4', 'K6'):
            with self.assertRaises(ValueError):
                h.check_routes(mode, Counter(nest_dsq=2, nest_default=6), 8)
        with self.assertRaises(ValueError):
            h.check_routes('K6', Counter(nest_dsq=8, nest_escape=1), 8)

    def test_quantile(self):
        self.assertEqual(h.quantile(range(1, 97), 50), 48)
        self.assertEqual(h.quantile(range(1, 97), 99), 96)

    def test_live_code_with_stubbed_kernel_helpers(self):
        # Compile the actual decision and existing idle-claim helper from C.
        # Only kernel inputs/side effects are mocked. The VMs test real dispatch.
        src = Path(h.guest.__file__).resolve().parents[3]/'src/lockcoop/src/sched_ext'
        text = (src/'scx_lockcoop.bpf.c').read_text()
        helper = text[text.index('static __always_inline s32 dispatch_prev_cpu_if_idle'):
                      text.index('static __always_inline s32 dispatch_default')]
        gate = text[text.index('if (ka_lab && ka_queue_escape'):].split('#endif', 1)[0]
        harness = Path(__file__).with_name('gate.c.in').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp)/'gate'
            subprocess.run(['cc','-x','c','-std=c11','-Wall','-Werror','-o',exe,'-'],
                           input=harness.replace('@HELPER@',helper).replace('@GATE@',gate),
                           text=True, check=True)
            subprocess.run([exe], check=True)


if __name__ == '__main__':
    unittest.main()
