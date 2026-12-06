#!/usr/bin/env python3
"""Check that the judge rejects specific corruptions of real pilot records."""
import argparse
from pathlib import Path

from judge import case_errors, decode


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pilot", type=Path)
    args = ap.parse_args()
    cases = [
        ("on", "sequence", "phase", "first", "e1", 89),
        ("on", "sequence", "phase", "first", "e2", 19),
        ("on", "sequence", "phase", "second", "e1", 19),
        ("on", "sequence", "phase", "second", "wb", 0),
        ("on", "sequence", "phase", "late_wait", "lb", 0),
        ("on", "sequence", "phase", "exclusive", "read_cs", 1),
        ("on", "cancel_first", "phase", "reopened", "e1", 19),
        ("on", "cancel_first", "check", "full", "rc", 0),
        ("on", "cancel_second", "phase", "reopened", "e2", 19),
        ("on", "cancel_second", "phase", "reopened", "g1", 0),
        ("off", "sequence", "phase", "first", "e1", 19),
        ("off", "sequence", "phase", "first", "wb", 0),
        ("off", "cancel_first", "phase", "first", "drain", 0),
        ("off", "cancel_first", "phase", "first", "ws", 2),
        ("off", "cancel_second", "phase", "retry_exclusive", "raw", 1),
        ("off", "cancel_second", "event", "cancel", "rc", 0),
    ]
    for arm, case, discriminator, name, field, value in cases:
        serial = (args.pilot / f"01-{arm}.serial.txt").read_text()
        rows, errors = decode(serial)
        rows = [r for r in rows if r["case"] == case]
        assert not errors and not case_errors(case, arm, rows), (arm, case)
        chosen = [r for r in rows if r.get(discriminator) == name]
        assert len(chosen) == 1
        chosen[0][field] = value
        assert case_errors(case, arm, rows), (arm, case, name, field)
        print(f"rejected {arm}/{case}/{name}/{field}={value}")
    print(f"{len(cases)}/{len(cases)} corruptions rejected")


if __name__ == "__main__":
    main()
