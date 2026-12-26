# SPDX-License-Identifier: MIT
"""Synthetic parser checks, never evidence of an actual kernel execution."""
from itertools import permutations
import unittest
from sources import verify


def synthetic_lines(legacy=False):
    # Use independently stated numeric priorities and bitmask transitions.
    profiles = ((79, 49, 29), (49, 49, 79), (49, 49, 29), (49, 49, 49))
    arrivals = ((0, 1, 2), (1, 0, 2))
    lines = []
    for profile, levels in enumerate(profiles[:1] if legacy else profiles):
        for order, arrival in enumerate(arrivals[:1] if profile == 0 else arrivals):
            for withdrawal, departure in enumerate(permutations(range(3))):
                masks = (0, 1 << arrival[0], (1 << arrival[0]) | (1 << arrival[1]),
                         7, 7 ^ (1 << departure[0]), 1 << departure[2], 0, 0)
                for step, mask in enumerate(masks):
                    actual = sorted([120] + [p for i, p in enumerate(levels)
                                             if mask & (1 << i)])[0]
                    if not legacy:
                        lines.append(f"SOURCE_MATRIX {profile} {order} {withdrawal} "
                                     f"{step} {mask} {mask} 120 {actual}")
                    if profile == 0 and 4 <= step <= 6:
                        lines.append(f"SOURCE order={withdrawal} step={step-4} "
                                     f"mask={mask} effective={actual}")
    lines.append("SOURCE PASS")
    if not legacy:
        lines.append("SOURCE_MATRIX PASS")
    lines.append("GUEST_DONE")
    return lines


class SourceAuditTests(unittest.TestCase):
    def test_complete_matrix_and_legacy(self):
        self.assertEqual(verify("\n".join(synthetic_lines())), (18, 336))
        self.assertEqual(verify("\n".join(synthetic_lines(True)), legacy=True), (18, 0))

    def test_legacy_cannot_sign_new_matrix(self):
        with self.assertRaises(ValueError):
            verify("\n".join(synthetic_lines(True)))
        with self.assertRaises(ValueError):
            verify("\n".join(synthetic_lines()), legacy=True)

    def test_kernel_diagnostics_anywhere(self):
        markers = ("BUG:", "WARNING:", "Kernel panic", "Oops:", "Call Trace:",
                   "scheduling while atomic", "soft lockup")
        for legacy in (True, False):
            base = synthetic_lines(legacy)
            for marker in markers:
                for lines in ([marker] + base, base + [marker]):
                    with self.subTest(legacy=legacy, marker=marker):
                        with self.assertRaises(ValueError):
                            verify("\n".join(lines), legacy=legacy)

    def test_incomplete_or_duplicate_terminal(self):
        for legacy in (True, False):
            base = synthetic_lines(legacy)
            for lines in (base[:-1], base + ["GUEST_DONE"],
                          base[:-1] + ["prefix GUEST_DONE suffix"]):
                with self.subTest(legacy=legacy, length=len(lines)):
                    with self.assertRaises(ValueError):
                        verify("\n".join(lines), legacy=legacy)

    def test_missing_or_wrong_witness(self):
        lines = synthetic_lines()
        row = next(i for i, line in enumerate(lines)
                   if line.startswith("SOURCE_MATRIX 1 0 0 2 "))
        with self.assertRaises(ValueError):
            verify("\n".join(lines[:row] + lines[row+1:]))
        fields = lines[row].split()
        fields[6] = "0"
        lines[row] = " ".join(fields)
        with self.assertRaises(ValueError):
            verify("\n".join(lines))


if __name__ == "__main__":
    unittest.main()
