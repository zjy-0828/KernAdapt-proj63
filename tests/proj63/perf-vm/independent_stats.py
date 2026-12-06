#!/usr/bin/env python3
"""Independently reduce raw TCG serial records at the cold-boot level."""
import argparse
import csv
import json
import math
import re
import statistics
from pathlib import Path


def quantile(values, percent):
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def write_csv(path, rows):
    with path.open("x", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def perf(directory, output, expected_blocks):
    comparisons = {"mutex": ("base", "mutex"), "rwsem": ("mutex", "rwsem"),
                   "rwlock": ("rwsem", "rwlock"), "group": ("rwsem", "group")}
    boots = {}
    blocks = set()
    for log in sorted(directory.glob("*.serial.txt")):
        block, arm = log.name.split(".")[0].split("-")
        blocks.add(block)
        s = log.read_text()
        assert "P63P done" in s and "Power down" in s, log
        for kind in comparisons:
            for mode, count in [("solo", 512), ("inversion", 128)]:
                data = re.findall(rf"P63P raw {kind} {mode} (\d+) ([\d: -]+)", s)
                waits = []
                boosts = 0
                for offset, vector in data:
                    assert int(offset) == len(waits), log
                    for encoded in vector.split():
                        numbers = [int(v) for v in encoded.split(":")]
                        assert len(numbers) == (1 if mode == "solo" else 5), log
                        waits.append(numbers[0])
                        boosts += int(mode == "inversion" and numbers[-1] == 19)
                headers = re.findall(rf"P63P case {kind} {mode} (\d+) (\d+) (\d+)", s)
                assert len(headers) == 1 and len(waits) == count and int(headers[0][0]) == count, log
                boots[block, arm, kind, mode] = (waits, int(headers[0][1]), headers[0][2], boosts)
    declared_blocks = json.loads((directory / "run.json").read_text())["blocks"]
    assert declared_blocks == expected_blocks and expected_blocks > 0
    assert blocks == {f"{i:02}" for i in range(1, expected_blocks + 1)}
    assert len(boots) == len(blocks) * 5 * 4 * 2
    summary = []
    for kind, (a, b) in comparisons.items():
        for mode in ("solo", "inversion"):
            vals = {}
            for block in sorted(blocks):
                off, on = (boots[block, arm, kind, mode] for arm in (a, b))
                assert off[2] == on[2]
                for arm, (waits, elapsed, _, boosts) in zip((a, b), (off, on)):
                    vals[arm, block] = dict(ops_s=len(waits)*1e9/elapsed,
                        p50_ns=quantile(waits, 50), p95_ns=quantile(waits, 95),
                        p99_ns=quantile(waits, 99), maximum_ns=max(waits), boosts=boosts)
            for m in ("ops_s", "p50_ns", "p95_ns", "p99_ns", "maximum_ns"):
                x = [vals[a, n][m] for n in sorted(blocks)]
                y = [vals[b, n][m] for n in sorted(blocks)]
                delta = [(j/i-1)*100 for i, j in zip(x,y)]
                summary.append(dict(kind=kind,mode=mode,metric=m,blocks=len(x),
                    off=statistics.median(x),on=statistics.median(y),
                    median_pair_pct=statistics.median(delta),positive=sum(d>0 for d in delta),
                    off_boosts=sum(vals[a,n]["boosts"] for n in blocks),
                    on_boosts=sum(vals[b,n]["boosts"] for n in blocks)))
    write_csv(output, summary)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to validate the evidence.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("serial_directory", type=Path)
    p.add_argument("output_csv", type=Path)
    p.add_argument("--blocks", type=int, required=True)
    args = p.parse_args()
    perf(args.serial_directory, args.output_csv, args.blocks)
