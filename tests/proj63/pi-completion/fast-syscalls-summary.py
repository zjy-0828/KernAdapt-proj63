"""Verify the positive syscall control plus all four post-window repetitions."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
folder=Path(sys.argv[1])
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("boot","clock","pass","futex","wall_ns","cpu_ns","voluntary","involuntary"))
for path in sorted(folder.glob("*.serial")):
    raw=path.read_bytes()
    text=raw.decode()
    meta=json.loads(path.with_suffix(".json").read_text())
    assert meta["boot"] and meta["sha"]==hashlib.sha256(raw).hexdigest()
    clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",text)
    assert len(clocks)==2
    rows=[dict(re.findall(r"(\w+)=(\d+)",s)) for s in text.splitlines() if s.startswith("FAST_PATH ")]
    assert [int(x["pass"]) for x in rows]==list(range(5)) and rows[0]["futex"]=="1"
    for r in rows: out.writerow((path.stem,"/".join(clocks),*(r[k] for k in ("pass","futex","wall_ns","cpu_ns","voluntary","involuntary"))))
