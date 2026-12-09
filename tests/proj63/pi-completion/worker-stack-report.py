"""Count sampled instruction pointers separately from inclusive frames."""
from pathlib import Path
from collections import Counter
import csv
import hashlib
import json
import re
import sys

folder=Path(sys.argv[1])
writer=csv.writer(sys.stdout,lineterminator="\n")
writer.writerow(("boot","clock","symbol","direct","inclusive","all_samples"))
for path in sorted(folder.glob("*.serial")):
    raw=path.read_bytes()
    text=raw.decode()
    meta=json.loads(path.with_suffix(".json").read_text())
    assert meta["boot"] and meta["sha"]==hashlib.sha256(raw).hexdigest()
    syms=dict(re.findall(r"WORKER_SYMBOL ip=(\w+) base=\w+ name=(\S+)",text))
    direct=Counter()
    inclusive=Counter()
    clocks=re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",text)
    for mode,ip,chain in re.findall(r"WORKER_STACK mode=(\d+) ip=(\w+)([^\n]*)",text):
        leaf=syms.get(ip,"unresolved")
        direct[leaf]+=1
        inclusive.update({leaf}|{syms[x] for x in chain.split() if x in syms})
    n=sum(direct.values())
    m=re.search(r"WORKER_PROFILE samples=(\d+) bytes=(\d+) capacity=(\d+)",text)
    assert m and n==int(m[1]) and int(m[2])<int(m[3])//2
    for name in sorted(inclusive):
        writer.writerow((path.stem,"/".join(clocks),name,direct[name],inclusive[name],n))
