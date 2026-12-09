"""Independently verify every returned document hash in a completed SQL guest series."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

args=argparse.ArgumentParser()
args.add_argument("root",type=Path)
args.add_argument("--blob",action="store_true",help="require incremental BLOB API on every boot")
args.add_argument("--conditional-ack", action="store_true", help="require generation-conditional handoff")
args.add_argument("--overlap-restore", action="store_true", help="require restoration proof before acknowledgement")
opts=args.parse_args()
root=opts.root
pages=[bytes((page*31+i*47+i//7)&255 for i in range(16384)) for page in range(64)]
expected={}
for mode,n in ((0,8),(1,128)):
    for i in range(n):
        generation=i+1+mode*10000
        h=14695981039346656037 ^ generation
        for value in pages[generation%64]:
            h=((h^value)*1099511628211)&0xffffffffffffffff
        expected[mode,i]=h
out=csv.writer(sys.stdout,lineterminator="\n")
out.writerow(("boot","arm","verified_negative","verified_positive","verified_donations","helped_positive"))
for i,group in enumerate(json.loads((root/"plan.json").read_text())["groups"],1):
    for j,arm in enumerate(group,1):
        tag=f"{i:02}-{j}-{arm}"
        raw=(root/(tag+".serial")).read_bytes()
        meta=json.loads((root/(tag+".json")).read_text())
        assert meta["boot"] and hashlib.sha256(raw).hexdigest()==meta["sha"]
        t=raw.decode()
        assert "SQL_SERVICE sqlite=3.37.2 documents=64 blob_bytes=16384 expected=independent" in t
        if ("SQL_BLOB direct=1 readonly=1" in t)!=opts.blob:
            raise ValueError(f"{tag}: wrong SQLite service variant")
        if re.findall(r"^HANDOFF conditional=(\d+) owner_check=1\s*$",t,re.M) != [str(int(opts.conditional_ack))]:
            raise ValueError(f"{tag}: wrong handoff protocol")
        markers=[line for line in t.splitlines() if line.startswith("RESTORE_CHECK ")]
        required=["RESTORE_CHECK after_unlock=1 before_ack=1"] if opts.overlap_restore else []
        if markers != required:
            raise ValueError(f"{tag}: wrong restoration check placement")
        rows=[dict((k,int(v)) for k,v in re.findall(r"(\w+)=(-?\d+)",s)) for s in t.splitlines() if s.startswith("FIXTURE_ROW ")]
        assert [(r["mode"],r["seq"]) for r in rows]==list(expected)
        for r in rows:
            assert r["checksum"]==expected[r["mode"],r["seq"]]
            assert r["donate"]==(-81 if r["mode"] else 20) and r["restored"]==20
            assert r["helped"] in ((0,1) if arm=="f" and r["mode"] else (0,))
        out.writerow((tag,arm,8,128,128,sum(r["helped"] for r in rows)))
