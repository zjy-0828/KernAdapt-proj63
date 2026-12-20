# SPDX-License-Identifier: MIT
"""Check one stage3 guest.py reserve boot. Run with python3 -IB."""
from pathlib import Path
import json, re, sys, hashlib

def require(condition, reason):
    if not condition:
        raise ValueError(reason)

def parse(raw):
    require(not re.search(r"KA_CANCEL FAIL|Kernel panic|WARNING:|BUG:|possible circular locking", raw), "guest fault")
    require(raw.count("KA_CANCEL BEGIN") == raw.count("KA_CANCEL END") == 1, "boot count")
    begin = re.search(r"KA_CANCEL BEGIN mode=reserve cpus=([46]) ", raw)
    end = re.search(r"KA_CANCEL END mode=reserve total=300 cancel=300 within100ms=(\d+) grants=0 reacquire=300\s*$", raw, re.M)
    require(begin and end and begin.end() < end.start(), "boot markers")
    rows = re.findall(r"KA_RESERVE n=(\d+) slot=([01]) anon=([01]) response_ns=(\d+) clean=1 reacquire=1\s*$", raw[begin.end():end.start()], re.M)
    require(len(rows) == raw.count("KA_RESERVE") == 300, "incomplete or extra rows")
    ns = []
    for i, row in enumerate(rows):
        n, slot, anon, delay = map(int, row)
        require((n, slot, anon) == (i+1, i%3 == 1, i%3 == 2), "order or case")
        require(delay <= 5_000_000_000, "timeout")
        ns.append(delay)
    timely = sum(v <= 100_000_000 for v in ns)
    require(timely == int(end[1]), "wrong aggregate")
    return dict(cpus=int(begin[1]), total=len(ns), within100ms=timely, maximum_ns=max(ns))

if __name__ == "__main__":
    d = Path(sys.argv[1])
    raw = (d / "serial.log").read_bytes()
    meta = json.loads((d / "result.json").read_bytes())
    result = parse(raw.decode(errors="replace"))
    require(meta["ok"] is True and meta["cpus"] == result["cpus"] and "ka_cancel=reserve" in meta["cmd"][-1].split(), "guest identity")
    print(json.dumps(dict(result, kernel=meta["kernel"], serial_sha256=hashlib.sha256(raw).hexdigest())))
