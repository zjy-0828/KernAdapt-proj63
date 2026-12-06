#!/usr/bin/env python3
"""Count admissions inside the pressure window directly from each cold-boot log."""
import argparse
import csv
import re
from pathlib import Path


def records(text, name, scenario):
    pattern = rf"P63FAIR_{name} case={scenario} ([^\r\n]+)"
    return [dict(re.findall(r"(\w+)=([^\s]+)", line)) for line in re.findall(pattern,text)]


def inspect(path):
    text = path.read_text()
    assert text.count("P63FAIR_END") == 1 and "Power down" in text, path
    rows = []
    for case in ("queue_equal", "queue_mixed"):
        samples = records(text, "SAMPLE", case)
        wins = sorted(records(text, "WIN", case), key=lambda r: int(r["step"]))
        order = [r["id"] for r in sorted(samples, key=lambda r: int(r["acquire"]))]
        assert order == [r["id"] for r in wins] and len(order) == (3 if case == "queue_equal" else 9), path
        first = [r for r in records(text, "QUEUE", case) if r["step"] == "-1"]
        assert len(first) == 3 and [r["waiter"] for r in first] == ["0","1","2"], path
        rows.append(dict(boot=path.name,case=case,actor="order",in_window=" ".join(order)))
    for case in ("load_equal", "load_mixed"):
        window, = records(text, "WINDOW", case)
        begin, mid, cut, drained = [int(window[k]) for k in ("begin","mid","cut","drain")]
        assert begin < mid < cut <= drained
        for actor in range(3):
            samples = [r for r in records(text, "SAMPLE", case) if int(r["id"]) == actor]
            assert [int(r["seq"]) for r in samples] == list(range(len(samples))) and samples, path
            elapsed, pressure, count, drained_count, waiting_at_cut = [], [], 0, 0, 0
            for r in samples:
                start, acquired, released = [int(r[k]) for k in ("request","acquire","release")]
                assert begin <= start <= acquired <= released <= drained, path
                elapsed.append(acquired-start)
                if start <= cut:
                    pressure.append(min(cut, acquired)-start)
                count += acquired <= cut
                drained_count += acquired > cut
                waiting_at_cut += start <= cut < acquired
            rows.append(dict(boot=path.name,case=case,actor=actor,in_window=count,
                             after_cut=drained_count,waiting_at_cut=waiting_at_cut,
                             max_wait_ns=max(elapsed),max_wait_before_cut_ns=max(pressure,default=0),
                             duration_ns=cut-begin))
        reads = records(text, "READS", case)
        assert len(reads) == 3, path
        for r in reads:
            rows.append(dict(boot=path.name,case=case,actor="reader"+r["id"],
                             in_window=int(r["first"])+int(r["second"]),first_half=int(r["first"]),
                             second_half=int(r["second"]),after_cut=int(r["drain"]),duration_ns=cut-begin))
    return rows


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without -O to validate the evidence.")
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--pairs", type=int, required=True)
    args = p.parse_args()
    logs = sorted(args.directory.glob("*.serial.txt"))
    expected = {f"{i:02}-{arm}.serial.txt" for arm in ("control","debug") for i in range(1, args.pairs+1)}
    assert logs and {path.name for path in logs} == expected
    rows = [r for path in logs for r in inspect(path)]
    with args.output.open("x", newline="") as stream:
        w = csv.DictWriter(stream, fieldnames=list(dict.fromkeys(k for r in rows for k in r)))
        w.writeheader()
        w.writerows(rows)
