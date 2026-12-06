#!/usr/bin/env python3
"""Verify the primary endpoints independently from rwlock serial records."""
import argparse
import csv
import hashlib
import json
import re
import statistics
from pathlib import Path


def insist(value, message):
    if not value:
        raise ValueError(str(message))


def raw(path):
    data = path.read_text()
    head = re.findall(r"P63P case rwlock solo 512 (\d+) (\d+)", data)
    insist(len(head) == 1, path)
    samples = []
    for offset, seq in re.findall(r"P63P raw rwlock inversion (\d+) ([0-9: \-]+)", data):
        insist(int(offset) == len(samples),path)
        for encoded in seq.split():
            wait,owner,mid_start,mid_end,prio = map(int,encoded.split(":"))
            insist(0 <= owner <= wait and mid_start < mid_end and prio in {19,89}, path)
            samples.append((wait,owner,prio))
    insist(len(samples) == 128,path)
    # nearest-rank ceil(99/100 * 128) = 127
    tail = sorted(samples,key=lambda s:s[0])[126]
    return 512e9/int(head[0][0]),tail[0],tail[1],tail[0]-tail[1],tail[2],sum(s[2]==19 for s in samples)


def verify(folder, out):
    manifest=json.loads((folder/"manifest.json").read_text())
    summary=list(csv.DictReader((folder/"summary.csv").open()))
    boots=list(csv.DictReader((folder/"boots.csv").open()))
    rows, changes, hashes = [], {}, set()
    for index,(block,rev,arm) in enumerate(manifest["order"],1):
        stem=f"{block:02}-{arm}"
        serial=folder/rev/(stem+".serial.txt")
        digest=hashlib.sha256(serial.read_bytes()).hexdigest()
        meta=json.loads((folder/rev/(stem+".json")).read_text())
        insist(meta["index"] == index and meta["serial_sha256"] == digest and digest not in hashes,serial)
        hashes.add(digest)
        speed,p99,owner,handoff,prio,boosts=raw(serial)
        if arm=="rwsem":
            insist(boosts==0,serial)
        matching=[r for r in boots if (r["version"],r["arm"],r["block"],r["kind"])==(rev,arm,str(block),"rwlock")]
        mapped={r["load"]:r for r in matching}
        insist(len(matching)==2 and abs(float(mapped["solo"]["rounds_per_s"])-speed)<1e-6 and
               int(mapped["inversion"]["p99_ns"])==p99 and int(mapped["inversion"]["boosted"])==boosts,serial)
        rows.append(dict(block=block,version=rev,arm=arm,solo_ops_s=speed,p99_ns=p99,
                         preunlock_at_p99_ns=owner,remaining_at_p99_ns=handoff,prio_at_p99=prio,boosted=boosts))
        changes[rev,arm,block] = speed,p99
    insist(len(hashes)==48 and len(changes)==48,"expected 12 complete blocks")
    for l,metric,k in (("solo","rounds_per_s",0),("inversion","p99_ns",1)):
        for contrast in ("on_new_old","off_new_old","new_on_off","old_on_off","normalized_on_new_old"):
            deltas=[]
            for b in range(1,13):
                a,bb,c,d=[changes[rev,arm,b][k] for rev in ("old","new") for arm in ("rwsem","rwlock")]
                delta={"old_on_off":bb/a,"new_on_off":d/c,"on_new_old":d/bb,"off_new_old":c/a,
                       "normalized_on_new_old":(d/c)/(bb/a)}[contrast]
                deltas.append(100*(delta-1))
            entry,=[r for r in summary if (r["contrast"],r["load"],r["metric"])==(contrast,l,metric)]
            insist(abs(float(entry["median_pct"])-statistics.median(deltas))<1e-8 and
                   int(entry["higher"])==sum(x>0 for x in deltas) and int(entry["lower"])==sum(x<0 for x in deltas),entry)
    with out.open("x",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("48 serial logs; both primary endpoints; five paired contrasts match")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("folder",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    verify(a.folder,a.out)
