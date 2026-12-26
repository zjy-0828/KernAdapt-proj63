# SPDX-License-Identifier: MIT
"""Verify source aggregation from the declared fixture protocol, not its tree."""
import argparse
import gzip
from itertools import permutations
from pathlib import Path
import re


# Linux's FIFO priorities map to numeric priorities 99 - FIFO level.
PROFILES = ((20, 50, 70), (50, 50, 20), (50, 50, 70), (50, 50, 50))
ARRIVALS = ((0, 1, 2), (1, 0, 2))
WITHDRAWALS = tuple(permutations(range(3)))
BASE = 120
ERRORS = re.compile(r"BUG:|WARNING:|Kernel panic|Oops:|Call Trace:|scheduling while atomic|soft lockup")


def effective(profile, active):
    return min([BASE] + [99 - PROFILES[profile][i] for i in active])


def expected_matrix():
    for profile in range(len(PROFILES)):
        for order, arrival in enumerate(ARRIVALS[:1 if profile == 0 else 2]):
            for withdrawal, departure in enumerate(WITHDRAWALS):
                active = set()

                def row(step):
                    mask = sum(1 << i for i in active)
                    # The membership witness must match the declared live set.
                    return (profile, order, withdrawal, step, mask, mask,
                            BASE, effective(profile, active))

                yield row(0)
                for step, source in enumerate(arrival, 1):
                    active.add(source)
                    yield row(step)
                for step, source in enumerate(departure, 4):
                    active.remove(source)
                    yield row(step)
                yield row(7)


def expected_legacy():
    for withdrawal, departure in enumerate(WITHDRAWALS):
        active = set(range(3))
        for step, source in enumerate(departure):
            active.remove(source)
            yield (withdrawal, step, sum(1 << i for i in active),
                   effective(0, active))


def verify_rows(actual, expected, label):
    if len(actual) != len(expected):
        raise ValueError(f"{label}: expected {len(expected)} rows, got {len(actual)}")
    for i, (got, want) in enumerate(zip(actual, expected), 1):
        if got != want:
            raise ValueError(f"{label} row {i}: got {got}, expected {want}")


def verify(text, legacy=False):
    if ERRORS.search(text):
        raise ValueError("kernel diagnostic in serial log")
    lines = text.splitlines()
    if lines.count("SOURCE PASS") != 1 or lines.count("GUEST_DONE") != 1:
        raise ValueError("missing or duplicate SOURCE PASS / GUEST_DONE")
    source_done = lines.index("SOURCE PASS")
    guest_done = lines.index("GUEST_DONE")
    if source_done >= guest_done:
        raise ValueError("invalid SOURCE / GUEST_DONE order")
    legacy_rows = []
    matrix_rows = []
    for position, line in enumerate(lines):
        if line.startswith("SOURCE order="):
            if position >= source_done:
                raise ValueError("SOURCE row after final marker")
            match = re.fullmatch(
                r"SOURCE order=(\d+) step=(\d+) mask=(\d+) effective=(\d+)", line)
            if not match:
                raise ValueError(f"invalid SOURCE row: {line}")
            legacy_rows.append(tuple(map(int, match.groups())))
        if line.startswith("SOURCE_MATRIX ") and line != "SOURCE_MATRIX PASS":
            if position >= source_done:
                raise ValueError("SOURCE_MATRIX row after SOURCE PASS")
            matrix_rows.append(tuple(map(int, line.split()[1:])))
    verify_rows(legacy_rows, list(expected_legacy()), "SOURCE")
    if legacy:
        if matrix_rows or "SOURCE_MATRIX PASS" in lines:
            raise ValueError("new matrix log requires full validation without --legacy")
    else:
        if lines.count("SOURCE_MATRIX PASS") != 1:
            raise ValueError("missing or duplicate SOURCE_MATRIX PASS")
        verify_rows(matrix_rows, list(expected_matrix()), "SOURCE_MATRIX")
        if not source_done < lines.index("SOURCE_MATRIX PASS") < guest_done:
            raise ValueError("invalid final markers order")
    return len(legacy_rows), len(matrix_rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy", action="store_true",
                        help="validate only historical distinct-priority logs, not the new matrix")
    parser.add_argument("logs", nargs="+", type=Path)
    args = parser.parse_args()
    for path in args.logs:
        if path.suffix == ".gz":
            with gzip.open(path, "rt", errors="replace") as stream:
                text = stream.read()
        else:
            text = path.read_text(errors="replace")
        old, new = verify(text, args.legacy)
        if args.legacy:
            print(path.name, old, "legacy withdrawal snapshots PASS (historical only)")
        else:
            print(path.name, old, "legacy withdrawal snapshots,", new,
                  "matrix snapshots PASS")


if __name__ == "__main__":
    main()
