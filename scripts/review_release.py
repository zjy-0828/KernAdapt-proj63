# SPDX-License-Identifier: MIT
"""Read-only cross-check of the published tables, prepared with AI assistance.

No guest, model service, Git history or network is required. This checks
archived summaries and paired values, not authenticity of the experiment.
"""
import csv
import json
from pathlib import Path
from statistics import median

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence" / "proj63"


def check(ok, detail):
    if not ok:
        raise ValueError(detail)


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as source:
        return list(csv.DictReader(source))


def compare(label, values, expected):
    check(len(values) == 12, f"{label}: expected 12 pairs")
    actual = round(median(values), 2)
    check(actual == expected, f"{label}: {actual} != {expected}")
    print(f"{label}: {actual:+.2f}% (paired median, 12 blocks)")


def changes(pairs):
    check(sorted(pairs) == list(range(1, 13)), "invalid block IDs")
    return [100 * (new / old - 1) for old, new in pairs.values()]


def review_tradeoffs(root):
    # Use percent change, not percent improvement. Positive time is a cost.
    study = root / "2026-12-18-kernadapt-cooperation" / "report"
    records = read_csv(study / "differences.csv")
    for scene, pair, metric, expected in [
        ("chain", "K0/K2", "t.M_finish.p50", 227.84),
        ("periodic", "K0/K4", "m.ordinary_rate", -48.25),
    ]:
        data = [r for r in records if (r["scene"], r["pair"], r["metric"])
                == (scene, pair, metric)]
        check(len(data) == 12, f"wrong row count: {metric}")
        pairs = {int(r["block"]): (float(r["benchmark"]), float(r["treatment"]))
                 for r in data}
        compare(f"{scene} {pair} {metric}", changes(pairs), expected)

    latency = root / "2026-12-16-latency"
    for folder, case, loops, arm, metric, expected in [
        ("accept", "20", "4800000", "F", "h_wait_ns", 95.91),
        ("backend", "18", "1600000", "L", "all_recorded_from_h_ns", 13.83),
    ]:
        data = read_csv(latency / folder / "role-pairs.csv")
        row, = [r for r in data if (r["id"], r["loops"], r["base"], r["test"],
                r["metric"], r["rank"]) == (case, loops, "N", arm, metric, "p99")]
        # The archive stores a reduction for each pair, so reverse its sign.
        compare(f"{folder} N/{arm} {metric} p99",
                [-float(v) for v in row["each_pct"].split()], expected)


def review_control(root):
    tables = root / "2026-12-20-control" / "results" / "tables"
    cycles = read_csv(tables / "cycles.csv")
    keys = {(r["scene"], r["phase"], r["block"]) for r in cycles}
    check(len(keys) == len(cycles) == 98, "invalid cycle count")
    check(sum(r["phase"] == "blocks" for r in cycles) == 84, "formal cycles")
    gates = read_csv(tables / "gates.csv")
    check(len(gates) == 225 and sum(r["qualified"] == "1" for r in gates) == 104,
          "timing qualification")
    boots = read_csv(tables / "boots.csv")
    check(len(boots) == 294 and
          {(r["scene"], r["phase"], r["block"], r["arm"]) for r in boots}
          == {(*key, arm) for key in keys for arm in "ABC"}, "arm coverage")
    fifo = {(int(r["block"]), r["arm"]): int(r["t.wait.p99"]) for r in boots
            if r["phase"] == "blocks" and r["scene"] == "fifo-read"}
    for base, expected in [("A", -44.35), ("B", 0.43)]:
        pairs = {b: (fifo[b, base], fifo[b, "C"]) for b in range(1, 13)}
        compare(f"FIFO {base}/C wait p99", changes(pairs), expected)
    decisions = read_csv(tables / "decisions.csv")
    long_read = [r for r in decisions if r["scene"] == "long-read"
                 and r["arm"] == "C" and r["phase"] == "blocks"]
    check(sorted(int(r["block"]) for r in long_read) == list(range(1, 13))
          and all(r["verdict"] == "rollback" and r["applied_next"] == "K0"
                  for r in long_read), "long-read rollback")
    print("Control: 98 blocks, 84 formal, 104/225 qualified, 12 long-read rollbacks")


def review_lock(root):
    folder = root / "2026-12-20-final"
    matrix = json.loads((folder / "matrix.json").read_text(encoding="utf-8"))
    summary = matrix["summary"]
    check(summary["completed"] and not summary["failed_or_unfinished"]
          and summary["covered"] == len(matrix["runs"]) == 48, "PI matrix")
    check((summary["blocks"], summary["cancels"], summary["held_typed_waits"])
          == (28800, 43200, 9600), "test counts")
    soak = json.loads((folder / "intervals.json").read_text(encoding="utf-8"))
    check(soak["rounds"] == 153063, "soak summary")
    print("Q archive: 48 configurations and 153063 rounds (recorded totals)")


def review_windows(path):
    raw = read_csv(path)
    data = {(int(r["block"]), int(r["window"]), r["arm"]): r for r in raw}
    expected = {(b, j, a) for b in range(1, 13)
                for j in range(0 if b <= 8 else 4, 12) for a in ("R", "Q")}
    check(len(raw) == len(data) and set(data) == expected, "window coverage")
    check(len({r["serial_sha256"] for r in raw}) == 24, "serial count")
    for block in range(1, 13):
        for arm in ("R", "Q"):
            ids = {v["serial_sha256"] for (b, _, a), v in data.items()
                   if b == block and a == arm}
            check(len(ids) == 1, "mixed serial identity")
    for row in raw:
        check(row["w2_pending"] in {"0", "1"} and int(row["w2_service"]) >= 0
              and int(row["w2_peak_ns"]) > 0 and int(row["w0_p99_ns"]) > 0,
              "invalid window value")
    for arm, zeros in (("R", 39), ("Q", 0)):
        group = [r for r in raw if r["arm"] == arm]
        check(sum(int(r["w2_service"]) == 0 for r in group) == zeros, arm)
    group = [r for r in raw if r["arm"] == "Q"]
    check(sum(int(r["w2_pending"]) for r in group) == 107, "pending at cutoff")
    check(max(int(r["w2_peak_ns"]) for r in group) == 7524182, "peak wait")
    check(min(int(r["w2_service"]) for r in group) == 74, "minimum service")
    print("Reservation: R 39/128, Q 0/128 zero-service windows; Q 107 pending at cutoff")
    for window, metric, count, expected_pct in [
        (1, "w0_p99_ns", 8, 10.87), (4, "w2_service", 7, -49.74)
    ]:
        values = []
        for (block, j, arm), row in data.items():
            if j == window and arm == "R" and int(row[metric]) > 0:
                ratio = int(data[block, j, "Q"][metric]) / int(row[metric])
                values.append(100 * (ratio - 1))
        check(len(values) == count and round(median(values), 2) == expected_pct, metric)
        print(f"Window {window} Q vs R: {metric} {expected_pct:+.2f}% ({count} pairs)")


def main():
    print("Signed change vs baseline: positive = increase; negative = decrease.")
    review_lock(EVIDENCE)
    review_windows(EVIDENCE.parents[1] / "docs" / "data" / "q-windows.csv")
    review_control(EVIDENCE)
    review_tradeoffs(EVIDENCE)
    print("PASS: archived tables only. No live kernel measurements.")


if __name__ == "__main__":
    main()
