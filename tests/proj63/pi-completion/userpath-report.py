from pathlib import Path
import csv
import hashlib
import json
import re
from statistics import median
import sys

root=Path(sys.argv[1])
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("block","native_clock","K_clock","mutex_K_native","atomics_K_native","relative_ratio"))
plan=json.loads((root/"plan.json").read_text())
for i,group in enumerate(plan["groups"],1):
    values={}
    for j,a in enumerate(group,1):
        tag=f"{i:02}-{j}-{a}"
        src=(root/(tag+".serial")).read_bytes()
        meta=json.loads((root/(tag+".json")).read_text())
        assert meta["boot"] and meta["sha"]==hashlib.sha256(src).hexdigest()
        text=src.decode()
        clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",text)
        rows=[dict(re.findall(r"(\w+)=(\d+)",s)) for s in text.splitlines() if s.startswith("USER_PATH ")]
        assert len(rows)==9 and rows[0]["futex"]=="1" and all(r["futex"]=="0" for r in rows[1:])
        times=[median(int(r["wall_ns"]) for r in rows[1:] if r["reference"]==k) for k in ("0","1")]
        values[a]=("/".join(clocks),*times)
    b,k=values["0"],values["9"]
    mutex=k[1]/b[1];atomics=k[2]/b[2]
    out.writerow((i,b[0],k[0],mutex,atomics,mutex/atomics))
