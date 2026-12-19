#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""In-memory checker tests. No synthetic boot record is saved. AI assisted."""
import copy
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review_joint as check


class TestJoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(sys.argv[1]).resolve()
        cls.joint = cls.root / "joint03"
        cls.locks = check.bind(cls.root)["lock_bases"]
        cls.data = check.read_boot(cls.joint / "joint")

    def test_short_and_mutations(self):
        self.assertEqual(check.verify(self.data, self.locks, 0)["rounds"], 100)
        self.assertEqual(len(check.negative(self.data, self.locks)), 24)

    def test_synthetic_parser_only(self):
        # Only exercise the grammar in memory. No identity or PASS receipt is produced.
        raw = self.data["serial"]
        fragment = re.search(r"KA_JOINT path=MS .*?\n.*?\n.*?\n.*?KA_JOINT tick .+?\n", raw)[0]
        ticks = [fragment.replace("round=1 ", f"round={1+100*i} ").replace(
                 "elapsed_ns=9208744", f"elapsed_ns={9208744+i*30000000000}") for i in range(61)]
        def parse(fragments, seconds=1801, duration=1801000000000):
            rows = raw.replace(fragment, "".join(fragments)).replace("ka_joint=0", f"ka_joint={seconds}")
            rows = rows.replace("BEGIN seconds=0", f"BEGIN seconds={seconds}")
            rows = rows.replace("rounds=100 elapsed_ns=49083008", f"rounds=6100 elapsed_ns={duration}")
            return check.parse_serial(rows, self.locks, seconds, check.PREFIX+check.EXTRAS+f"ka_joint={seconds}", 6)
        self.assertEqual(parse(ticks)["sampled_rounds"], 61)
        self.assertEqual(parse(ticks[:60], 1800)["sampled_rounds"], 60)
        for altered in [ticks[:60], ticks + ticks[-1:], ticks[:7]+ticks[8:],
                        ticks[:-1]+[ticks[-1].replace("owner=260", "owner=1")],
                        [s.replace("19,59,89", "19,89,59") if j == 31 else s for j, s in enumerate(ticks)]]:
            with self.assertRaises(ValueError):
                parse(altered)
        with self.assertRaises(ValueError):
            parse(ticks, duration=1800999999999)

    def test_matching_host(self):
        # Reuse the short-run real metadata and an explicitly synthetic task snapshot.
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent, prefix="test-host-") as tmp:
            root = Path(tmp)
            out = root / "logs/test"
            out.mkdir(parents=True)
            tasks = {k: dict(cpu=v["cpu"], mask=v["affinity"], schedstat=v["schedstat"], policy="test")
                     for k, v in self.data["before"].items()}
            samples = [dict(boot=(self.joint / "boot-id").read_text().strip(), monotonic_ns=10+i,
                            realtime_ns=50-i) for i in range(3)]
            samples[1]["qemu"] = dict(guest="joint03/test", tasks=tasks, kernel=check.IMAGE,
                                     start=self.data["identity"]["start"])
            def match(records):
                for tag, sample in zip(["before", "live", "after"], records):
                    (out / ("soak-"+tag+".json")).write_text(json.dumps(sample))
                return check.matching_host(root, self.joint / "test", self.data)
            self.assertEqual(match(samples)["outer_monotonic_ns"], 2)
            altered = copy.deepcopy(samples)
            altered[0]["boot"] = "wrong"
            with self.assertRaises(ValueError):
                match(altered)
            altered = copy.deepcopy(samples)
            altered[1]["monotonic_ns"] = 12
            with self.assertRaises(ValueError):
                match(altered)
            next(iter(tasks.values()))["mask"] = [99]
            with self.assertRaises(ValueError):
                match(samples)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
