"""Replay six comparisons and inspect acquisition order in case 18.

Run from the KernAdapt-PI root with Python 3.9 or newer. Standard library only.
"""
import csv
import gzip
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import median

base = Path("evidence/proj63/2026-12-16-latency/acceptance")
raw = base / "portable/requests.csv.gz"
hashes = {name: h for h, name in (s.split() for s in
          (raw.parent / "SHA256SUMS").read_text(encoding="utf-8").splitlines())}
if sha256(raw.read_bytes()).hexdigest() != hashes[raw.name]:
    raise ValueError("Input checksum mismatch")

arms = {1: "F", 2: "F", 3: "F", 11: "F", 12: "F", 18: "L"}
blocks = range(1, 13)
waits = defaultdict(list)
orders = defaultdict(list)
with gzip.open(raw, "rt", newline="", encoding="utf-8") as f:
    for r in csv.DictReader(f):
        case, boot = int(r["id"]), r["boot"]
        if r["stage"] != "run" or r["warmup"] != "0" or boot[-1] not in ("N", arms[case]):
            continue
        a, g, seq = (int(r[v]) for v in ("attempt", "got", "seq"))
        values = waits[case, boot]
        if seq != len(values) + 256 or g - a != int(r["wait_ns"]) or g <= a:
            raise ValueError((case, boot, seq))
        values.append(g - a)
        if case == 18:
            x = int(r["xgot"])
            if not 0 < int(r["xtry"]) < a < x or x == g or r["xobj"] != r["obj"]:
                raise ValueError(("order", boot, seq))
            orders[boot].append((g - a, x < g, seq, x - a))

with (base / "six/six-paired.csv").open(encoding="utf-8", newline="") as f:
    refs = {(int(r["id"]), r["test"], r["metric"]): r for r in csv.DictReader(f)
            if r["base"] == "N"}
print("case arm metric  improved   minimum   median   maximum   IQR(pp)")
for case, arm in arms.items():
    for b in blocks:
        for t in ("N", arm):
            values = waits[case, f"{b:02}-{t}"]
            if len(values) != 1024:
                raise ValueError((case, b, t, len(values)))
            values.sort()
    for metric, rank in (("p50", 512), ("p99", 1014), ("max", 1024)):
        reductions = []
        for b in blocks:
            n, y = (waits[case, f"{b:02}-{t}"][rank - 1] for t in ("N", arm))
            reductions.append(100 * (n - y) / n)
            if case == 18 and b == 9:
                print(f"  block 09 {metric}: N={n} ns, L={y} ns, change={-reductions[-1]:+.2f}%")
        ref = refs[case, arm, metric]
        if ref["timing_pass"] != "True" or reductions != list(map(float, ref["each_pct"].split())):
            raise ValueError((case, arm, metric))
        z = sorted(reductions)
        iqr = median(z[6:]) - median(z[:6])
        print(f"{case:4} {arm:>3} {metric:>6} {sum(v > 0 for v in z):5}/12"
              f" {z[0]:9.2f} {median(z):8.2f} {z[-1]:9.2f} {iqr:9.2f}")

for arm in ("N", "L"):
    groups = [orders[f"{b:02}-{arm}"] for b in blocks]
    print(arm, "X first by block:", [sum(x for _, x, _, _ in g) for g in groups])
    for first in (False, True):
        w = [v for g in groups for v, x, _, _ in g if first == x]
        if w:
            print(arm, "X first" if first else "H first", len(w), "range (ns)", min(w), max(w))
v, x, seq, offset = max(orders["09-L"])
print(f"09-L max: seq={seq}, X first={x}, xgot-attempt={offset} ns, got-xgot={v-offset} ns")
