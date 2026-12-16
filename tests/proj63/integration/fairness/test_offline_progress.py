"""Synthetic-only checks for the offline progress reference."""
import unittest
from itertools import combinations_with_replacement

from offline_progress import clipped_progress


def stamp(ns):
    return ("bootA/mono", ns)


class ProgressTest(unittest.TestCase):
    def test_edges_and_empty(self):
        for times, result in [
            ([], (0, 10)), ([2, 20, 21], (0, 10)),
            ([10, 20], (1, 10)), ([11], (1, 9)), ([19], (1, 9)),
            ([0, 12, 12, 18, 50], (3, 6)),
        ]:
            self.assertEqual(clipped_progress(stamp(10), stamp(20), map(stamp, times)), result)

    def test_all_small_ordered_streams(self):
        for size in range(5):
            for times in combinations_with_replacement(range(7), size):
                inside = [t for t in times if 1 <= t < 5]
                edges = [1, *inside, 5]
                expected = max(b - a for a, b in zip(edges, edges[1:]))
                actual = clipped_progress(stamp(1), stamp(5), map(stamp, times))
                self.assertEqual(actual, (len(inside), expected), times)

    def test_bad_types(self):
        for bad in [None, 3, (), ("mono",), ("mono", 2, 3), (1, 2),
                    stamp(False), stamp(1.0), stamp("2")]:
            for args in [(bad, stamp(5), []), (stamp(1), bad, []),
                         (stamp(1), stamp(5), [bad])]:
                with self.assertRaises(TypeError):
                    clipped_progress(*args)
        for bad_stream in [None, "", b"", {}, set()]:
            with self.assertRaises(TypeError):
                clipped_progress(stamp(1), stamp(5), bad_stream)

    def test_invalid_window_or_stream(self):
        for end in [stamp(1), stamp(0), ("bootB/mono", 5)]:
            with self.assertRaises(ValueError):
                clipped_progress(stamp(1), end, [])
        for events in [[stamp(-1)], [("", 1)], [(" mono", 1)], [stamp(3), stamp(2)],
                       [stamp(5), ("bootA/other", 6)], [stamp(8), stamp(7)]]:
            with self.assertRaises(ValueError):
                clipped_progress(stamp(1), stamp(5), events)


if __name__ == "__main__":
    unittest.main()
