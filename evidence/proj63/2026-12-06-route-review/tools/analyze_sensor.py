"""Recalculate the four paired cold boots per mode from their unchanged serial output."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
from statistics import median

from analyze_route import need, one, write_csv

ORDER = ((0, 1), (1, 0), (1, 0), (0, 1))
LABELS = {
    "throughput": "Throughput", "p99_bin_us": "Lock wait p99",
    "p999_bin_us": "Lock wait p99.9", "max_us": "Lock wait max",
    "jain": "Jain fairness", "zero_workers": "Zero-progress thr",
    "min_ops": "Ops/thread min", "total_ops": "Total ops",
}


def main(run, out):
    manifest = json.loads((run / "manifest.json").read_text())
    need(tuple(map(tuple, manifest["order"])) == ORDER, "counterbalancing")
    seen = set()
    boots = []
    last = manifest["start"]
    for block, order in enumerate(ORDER, 1):
        for sensor in order:
            stem = f"{block:02d}-sensor{sensor}"
            meta = json.loads((run / (stem + ".json")).read_text())
            raw = (run / (stem + ".serial.txt")).read_bytes()
            digest = sha256(raw).hexdigest()
            bid = manifest["id"] + "-" + stem
            need(meta["id"] == bid and (meta["block"], meta["sensor"]) == (block, sensor), stem)
            need(meta["valid"] and meta["status"] == 0 and meta["sha256"] == digest and digest not in seen, stem + " hash/status")
            need(last <= meta["start"] <= meta["end"], stem + " timing")
            seen.add(digest)
            last = meta["end"]
            s = raw.decode(errors="replace").replace("\r", "")
            for marker in (f"ROUTE_BOOT id={bid} arm=both profile=futex state=disabled cpus=0-3 clock=hpet",
                           f"ROUTE_SENSOR sensor={sensor}", "ROUTE_ATTACHED ops=lockcoop seq=1",
                           "P63ROUTE_DONE trials=8", f"ROUTE_DONE id={bid} arm=both active=enabled final=disabled",
                           "reboot: Power down"):
                need(s.count(marker) == 1, stem + " " + marker)
            need(not re.search(r"Kernel panic|BUG:|WARNING:.*? at ", s), stem + " kernel diagnostic")
            trials = re.findall(r"\bP63ROUTE trial=[^\n]+", s)
            need(len(trials) == 8, stem + " trial count")
            low_first = 0
            for i, trial in enumerate(trials):
                d = {k: int(v) for k, v in (kv.split("=") for kv in trial.split()[1:])}
                need((d["trial"], d["pi"], d["before"], d["waiting"], d["after"]) == (i, 1, 120, 19, 120), stem + " prio")
                need((d["class_before"], d["class_wait"], d["class_after"]) == (2, 3, 2), stem + " class")
                need((d["low_chk"], d["med_chk"]) == (3777572519, 4054221959), stem + " work")
                low_first += d["ns_unlock"] < d["ns_medium_end"]
            bench = one(r"^ROUTE_CONVOY_BEGIN\n([\s\S]*?)^ROUTE_CONVOY_END$", s)
            stats = {key: float(one("^" + re.escape(label) + r"\s*:\s*([0-9.]+)(?: |$)", bench)) for key, label in LABELS.items()}
            agg = one(r"^final aggregate counters:\n([\s\S]*?)(?=EXIT:|ROUTE_DONE)", s)
            nest, short, strong, denied = map(int, one(r"^path actions nest/short/strong/boost_denied=(\d+)/(\d+)/(\d+)/(\d+)", agg))
            need(nest + short + strong == 0 if sensor else nest + short + strong > 0, stem + " action counts")
            boots.append(dict(block=block, mode="sensor" if sensor else "action", nest=nest, short=short,
                              strong=strong, denied=denied, inherited=len(trials), low_first=low_first, **stats))
    out.mkdir(parents=True, exist_ok=False)
    write_csv(out / "per-boot.csv", boots)
    by = {(r["block"], r["mode"]): r for r in boots}
    rows = []
    for key in ("throughput", "p99_bin_us", "p999_bin_us", "max_us", "jain", "min_ops", "nest", "short", "zero_workers"):
        sensor = [by[b, "sensor"][key] for b in range(1, 5)]
        action = [by[b, "action"][key] for b in range(1, 5)]
        paired = [100 * (a / s - 1) for a, s in zip(action, sensor) if s]
        rows.append(dict(metric=key, sensor_median=median(sensor), action_median=median(action),
                         median_paired_pct=median(paired) if paired else "", increases=sum(a > s for a, s in zip(action, sensor))))
    write_csv(out / "comparison.csv", rows)
    print(f"{len(boots)} verified cold boots, {sum(r['inherited'] for r in boots)} PI trials")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    main(args.run, args.out)
