"""Recalculate historical paired H-wait P99 using the SHA-bound raw serials."""
import hashlib
import json
import re
from pathlib import Path
from statistics import median

base = Path(__file__).resolve().parents[2] / "evidence/log/performance/warm256"
source = json.loads((base / "evidence-manifest.json").read_text())["source"]
expected = {(i, arm) for i in range(1,7) for arm in ("e","u")}
keys = [(item["pair"], item["arm"]) for item in source["serial_files"]]
if len(keys) != 12 or set(keys) != expected:
    raise ValueError("need exactly six complete, unique E/U pairs")
if len({item["name"] for item in source["serial_files"]}) != 12:
    raise ValueError("serial input reused")
pairs = {}
for item in [source["plan"], source["summary"], *source["serial_files"]]:
    data = (base / "raw" / item["name"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != item["sha256"] or len(data) != item["bytes"]:
        raise ValueError(item["name"])
    if "arm" in item:
        rows = re.findall(rb"^FIXTURE_ROW mode=1 seq=(\d+) .*? wait_ns=(\d+) ", data, re.M)
        if [int(seq) for seq, _ in rows] != list(range(128)):
            raise ValueError(item["name"])
        pairs.setdefault(item["pair"], {})[item["arm"]] = sorted(int(wait) for _, wait in rows)[126]
ratios = []
for pair, arms in sorted(pairs.items()):
    ratios.append(arms["u"] / arms["e"])
    print(pair, arms["e"], arms["u"], ratios[-1])
print("Paired median", median(ratios), "reduction percent", 100*(1-median(ratios)))
