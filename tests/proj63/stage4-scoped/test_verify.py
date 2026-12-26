# SPDX-License-Identifier: MIT
"""Synthetic verifier tests. These inputs are not an executed kernel."""
import unittest
from verify import verify, census_plan, graph_plan, race_plan, scale_plan, exit_plan
from test_sources import synthetic_lines
from test_audit import bridge_lines, storm_lines

def rows(prefix, data):
    return [prefix + " " + " ".join(map(str, row)) for row in data] + [prefix + " PASS"]

def serial(body):
    # Exact normalized guest termination, preserving printable kernel prefix.
    return "\n".join("[    0.000031] " + line for line in body
                     if line not in ("GUEST_DONE", "reboot: Restarting system")) + \
        "\nGUEST_DONE\n[    1.001224] reboot: Restarting system\n"

def race_fixture():
    lines = []
    for n, strict, must_win, down in race_plan():
        lines.append(f"RACE progress={n} ok={must_win} intr={n-must_win}")
    lines.append(f"RACE PASS n={n} ok={must_win} intr={n-must_win} strict={strict} downgrade={down}")
    return lines

def fixtures():
    return [
        ("off", 1, rows("CENSUS", census_plan(False)), {"census": 30}),
        ("group", 1, rows("CENSUS", census_plan(True)) + synthetic_lines(),
         {"census": 100, "source": 18, "source_matrix": 336}),
        ("group", 8, rows("GRAPH", graph_plan()), {"graph_snapshots": 252, "nodes": 1404}),
        ("group", 9, race_fixture(), {"race_rounds": 100000}),
        ("group", 14, rows("READER_EXIT", exit_plan()), {"reader_exit_snapshots": 21}),
        ("scale", None, rows("SCALE", [("SCOPED", *r, 0, 0) for r in scale_plan()]),
         {"scale_cells": 105, "scale_records": 3038}),
        ("bridge", None, bridge_lines(), {"bridge_records": 2560, "bridge_dips": 0}),
        ("storm", None, storm_lines(), {"storm_rounds": 12000, "storm_dips": 0}),
    ]

class ScopedVerificationTests(unittest.TestCase):
    def test_complete(self):
        for fixture, mode, body, expected in fixtures():
            with self.subTest(fixture=fixture, mode=mode):
                self.assertEqual(verify(serial(body), fixture, mode), expected)

    def test_record_population(self):
        for fixture, mode, body, _ in fixtures():
            for broken in (body[1:], body[:1]+body, body[:2][::-1]+body[2:]):
                with self.subTest(fixture=fixture, mode=mode):
                    with self.assertRaises(ValueError):
                        verify(serial(broken), fixture, mode)

    def test_completion_and_errors(self):
        for fixture, mode, body, _ in fixtures():
            raw = serial(body)
            for bad in (raw.replace("GUEST_DONE\n", ""), raw + "GUEST_DONE\n",
                        raw.replace("reboot: Restarting system", "reboot: failure"),
                        raw + "WARNING: synthetic\n", raw + "Call Trace:\n",
                        raw + "RACE PASS\n"):
                with self.subTest(fixture=fixture, mode=mode):
                    with self.assertRaises(ValueError):
                        verify(bad, fixture, mode)

    def test_exit_source_retains(self):
        body = rows("READER_EXIT", exit_plan())
        body[3] = "READER_EXIT 0 3 0 120 49"
        with self.assertRaises(ValueError):
            verify(serial(body), "group", 14)

if __name__ == "__main__":
    unittest.main()
