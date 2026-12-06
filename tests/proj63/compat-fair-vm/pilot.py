"""Audit the original normal-reader pilot separately from active-reader coverage."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from judge import rows, only, ensure

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def audit_pilot(root):
    raw=root/"01-debug.serial.txt"
    meta=json.loads((root/"01-debug.json").read_text()); manifest=json.loads((root/"manifest.json").read_text())
    ensure(meta["status"]=="exited" and meta["returncode"]==0 and sha(raw)==meta["serial_sha256"],"pilot integrity")
    ensure(sha(root/"debug.config")==manifest["images"]["debug"]["config_sha256"],"pilot configuration")
    for n in ("fair.c","compat.c","build.sh","judge.py","measurement.py","guest-init","initramfs.list"):
        ensure(sha(root/"original"/n)==manifest["inputs"]["tests/proj63/compat-fair-vm/"+n],n)
    serial=raw.read_text(errors="replace")
    ensure(serial.count("P63FAIR_END")==1 and serial.count("reboot: Power down")==1 and "Kernel panic" not in serial,"pilot exit")
    result=[]
    for case in ("load_equal","load_mixed"):
        for i in (3,4,5):
            def find(tag):
                return only([r for r in rows(serial,tag) if r["case"]==case and int(r["id"])==i])
            a,halves,c=find("ACT"),find("READS"),find("COUNT")
            ensure(a["fifo"]=="0" and int(a["cpu"])==i-2,"normal reader")
            n=[int(halves[k]) for k in ("first","second","drain")]
            ensure(sum(n)==int(c["completed"]),"acquisition accounting")
            result.append(dict(case=case,reader=i,scheduler="SCHED_NORMAL",first=n[0],second=n[1],after_cut=n[2],total=sum(n)))
    wins=[int(r["id"]) for r in rows(serial,"WIN") if r["case"]=="queue_mixed"]
    ensure(wins==[1,2,1,2,1,2,1,2,0],"pilot queue")
    return result
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("pilot",type=Path);args=p.parse_args()
    data=audit_pilot(args.pilot)
    import sys
    w=csv.DictWriter(sys.stdout,fieldnames=data[0]);w.writeheader();w.writerows(data)
