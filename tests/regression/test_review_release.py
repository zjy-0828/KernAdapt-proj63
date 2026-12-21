# SPDX-License-Identifier: MIT
"""Offline regression tests for the Codex-assisted results checker."""
import contextlib
import csv
import importlib.util
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("review", ROOT / "scripts/review_release.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


class ReleaseTests(unittest.TestCase):
    def test_archive(self):
        with contextlib.redirect_stdout(io.StringIO()):
            review.main()

    def test_reject_incomplete_pairs(self):
        with self.assertRaises(ValueError):
            review.changes({n: (2, 1) for n in range(1, 12)})

    def test_direction(self):
        with self.assertRaises(ValueError):
            review.compare("direction", [13.83] * 12, -13.83)

    def test_bad_windows(self):
        original = review.read_csv(ROOT / "docs/data/q-windows.csv")
        for field, value in (("window", "1"), ("arm", "Q"), ("w2_service", "-1"),
                             ("w2_pending", "3"), ("serial_sha256", "0" * 64)):
            with self.subTest(field=field), TemporaryDirectory() as temp:
                changed = [dict(original[0], **{field: value}), *original[1:]]
                target = Path(temp) / "changed.csv"
                with target.open("w", newline="", encoding="utf-8") as f:
                    out = csv.DictWriter(f, fieldnames=list(original[0]))
                    out.writeheader()
                    out.writerows(changed)
                with self.assertRaises(ValueError):
                    review.review_windows(target)


if __name__ == "__main__":
    unittest.main()
