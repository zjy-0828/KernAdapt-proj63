"""Estimate the incremental thread CPU per timestamp in an ABBA arithmetic loop."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

folder = Path(sys.argv[1])
plan = json.loads((folder / "plan.json").read_text())
out = csv.writer(sys.stdout, lineterminator="\n")
out.writerow(("boot", "clock", "cpu_ns_per_read", "wall_ns_per_read", "checksum"))
checksums = set()
for block, group in enumerate(plan["groups"], 1):
    for pos, arm in enumerate(group, 1):
        tag = f"{block:02}-{pos}-{arm}"
        raw = (folder / f"{tag}.serial").read_bytes()
        meta = json.loads((folder / f"{tag}.json").read_text())
        if not meta["boot"] or meta["sha"] != hashlib.sha256(raw).hexdigest():
            raise ValueError(f"{tag}: boot or hash")
        serial = raw.decode().splitlines()
        clocks = [s.split()[-1] for s in serial if s.startswith("GUEST_CLOCK ")]
        observed = [dict(re.findall(r"(\w+)=(\d+)", s)) for s in serial if s.startswith("CLOCK_COST ")]
        if clocks != (["hpet"] * 2 if arm == "B" else ["tsc"] * 2):
            raise ValueError(f"{tag}: clock selection")
        if [(r["pass"], r["timed"], r["n"]) for r in observed] != [
                (str(i), str(timed), "100000") for i, timed in enumerate((0, 1, 1, 0))]:
            raise ValueError(f"{tag}: missing or out-of-order pass")
        checksums.update(r["checksum"] for r in observed)
        if len(checksums) != 1:
            raise ValueError(f"{tag}: arithmetic diverged")
        costs = []
        for key in ("cpu_ns", "wall_ns"):
            a, b, c, d = [int(r[key]) for r in observed]
            costs.append(round((b + c - a - d) / 200000, 3))
        out.writerow((tag, clocks[0], *costs, observed[0]["checksum"]))
