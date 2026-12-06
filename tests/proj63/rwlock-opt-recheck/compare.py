#!/usr/bin/env python3
"""Pair old/new, PI off/on on the original fixed-work guest fixture."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import statistics
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "perf-vm"))
import measure as original

PREVIOUS = HERE.parents[2] / "evidence/proj63/2026-12-06-perf/measurement"
ARMS = ("rwsem", "rwlock")  # comparison images with PI off and on
TREATMENTS = [(rev, arm) for rev in ("old", "new") for arm in ARMS]
CPUS = [16,18,20,22]
BLOCKS = 12


def order():
    # Four-treatment Williams crossover. Each treatment occupies each
    # position three times and every ordered adjacency occurs three times.
    for block in range(BLOCKS):
        for offset in (0, 1, 3, 2):
            yield block + 1, *TREATMENTS[(block + offset) % 4]


def validate(out, m):
    check = original.require
    baseline = json.loads((PREVIOUS / "run.json").read_text())
    check((m["blocks"], m["host_cpus"], m["args"]) == (BLOCKS, CPUS, original.ARGS), "protocol")
    check(m["order"] == [list(item) for item in order()], "balanced sequence")
    check(m["fixture"] == baseline["fixture_sha256"] == original.sha(HERE.parent/"perf-vm/fixture.c"), "fixture hash")
    check(m["decoder"] == baseline["runner_sha256"] == original.sha(Path(original.__file__)), "decoder hash")
    check(m["qemu_args"] == baseline["qemu_args"] and m["version"] == baseline["qemu_version"], "QEMU")
    source = {}
    for rev, arm in TREATMENTS:
        info = m[rev][arm]
        cfg = out/rev/(arm + ".config")
        check(original.sha(cfg) == info["config_sha256"], "config hash")
        check(original.config(cfg) == original.config(PREVIOUS/(arm + ".config")), "config changed")
        check(info["initrd_sha256"] == baseline["images"][arm]["initrd_sha256"], "initrd changed")
        if rev == "old":
            check(info["kernel_sha256"] == baseline["images"][arm]["kernel_sha256"], "old image replaced")
        source.setdefault(rev, info["source_id"])
        check(info["source_id"] == source[rev], "off/on source differs")
    check(m["old"]["rwlock"]["kernel_sha256"] != m["new"]["rwlock"]["kernel_sha256"], "candidate absent")
    check(source["old"] != source["new"], "candidate source identity")
    for rev in ("old", "new"):
        check(m[rev]["rwlock"]["kernel_sha256"] != m[rev]["rwsem"]["kernel_sha256"], "duplicate on/off")


def collect(out, old, new):
    out.mkdir(parents=True, exist_ok=False)
    qemu, env, version = original.qemu_command(old, "tcg")
    m = dict(blocks=BLOCKS,host_cpus=CPUS,args=original.ARGS,qemu_args=qemu,
             version=version,order=list(order()),fixture=original.sha(HERE.parent/"perf-vm/fixture.c"),
             decoder=original.sha(Path(original.__file__)))
    for rev, lab in (("old", old),("new", new)):
        (out/rev).mkdir()
        m[rev] = {arm:original.image(lab,arm,out/rev) for arm in ARMS}
    original.write_json(out/"manifest.json",m)
    m = json.loads((out/"manifest.json").read_text())
    validate(out,m)
    for index, (b, rev, arm) in enumerate(order(),1):
        stem = f"{b:02}-{arm}"
        path = out/rev/(stem + ".serial.txt")
        img = m[rev][arm]
        cmd = ["taskset","-c",",".join(map(str,CPUS)),*qemu,"-kernel",img["kernel"],
               "-initrd",img["initrd"],"-append",original.ARGS]
        print(index,rev,stem,flush=True)
        meta = dict(index=index,block=b,arm=arm,command=cmd,started_utc=datetime.now(timezone.utc).isoformat())
        start = time.monotonic()
        with path.open("xb") as fd:
            try:
                res = subprocess.run(cmd,env=env,stdout=fd,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,timeout=60)
                meta.update(status="exited",returncode=res.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog",returncode=None)
        meta.update(serial_sha256=original.sha(path),elapsed_s=time.monotonic()-start)
        original.write_json(out/rev/(stem + ".json"),meta)
        original.decode(out/rev,dict(m,images=m[rev]),b,arm,index)


def replay(out):
    m = json.loads((out/"manifest.json").read_text())
    validate(out,m)
    boots = []
    values = {}
    seen = set()
    for index,(b,rev,arm) in enumerate(order(),1):
        h = original.sha(out/rev/f"{b:02}-{arm}.serial.txt")
        original.require(h not in seen,"reused serial")
        seen.add(h)
        rows = original.decode(out/rev,dict(m,images=m[rev]),b,arm,index)
        for row in rows:
            boots.append(dict(version=rev,**row))
            if row["kind"] == "rwlock":
                values[b,rev,arm,row["load"]] = row
    original.write_csv(out/"boots.csv",boots)
    summaries, pairs = [], []
    for load in ("solo","inversion"):
        for metric in original.METRICS:
            groups = {}
            for b in range(1,BLOCKS+1):
                a,b1,c,d = (values[b,rev,arm,load][metric] for rev,arm in TREATMENTS)
                # For sensitivity, use the old and new off boots to normalize
                # the paired direct comparison of the two enabled kernels.
                for name,x,y in (("old_on_off",a,b1),("new_on_off",c,d),("on_new_old",b1,d),
                                 ("off_new_old",a,c),("normalized_on_new_old",b1/a,d/c)):
                    pct = 100*(y/x-1)
                    groups.setdefault(name,[]).append((x,y,pct))
                    pairs.append(dict(load=load,metric=metric,contrast=name,block=b,reference=x,test=y,pct=pct))
            for name,group in groups.items():
                xs,ys,ds=zip(*group)
                summaries.append(dict(load=load,metric=metric,contrast=name,blocks=len(ds),
                    reference=statistics.median(xs),test=statistics.median(ys),median_pct=statistics.median(ds),
                    higher=sum(v>0 for v in ds),lower=sum(v<0 for v in ds),minimum=min(ds),maximum=max(ds)))
    original.write_csv(out/"pairs.csv",pairs)
    original.write_csv(out/"summary.csv",summaries)
    print(f"{len(seen)} unique cold boots; {len(boots)} distributions; {sum(r['count'] for r in boots)} timed rounds")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old",type=Path)
    parser.add_argument("--new",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--replay",action="store_true")
    args=parser.parse_args()
    if not args.replay:
        if not (args.old and args.new):
            parser.error("supply --old and --new image labs")
        collect(args.out.resolve(),args.old.resolve(),args.new.resolve())
    replay(args.out.resolve())
