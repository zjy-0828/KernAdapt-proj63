#!/usr/bin/env python3
"""Read-only route experiment. Each configuration starts from a cold guest."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

ARMS=("plain","coop","pi","both")
ROWS=(("plain","coop","both","pi"),("coop","pi","plain","both"),
      ("pi","both","coop","plain"),("both","plain","pi","coop"))
MASK="12,14,16,18"

def stamp():
    return datetime.now(timezone.utc).isoformat()

def sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()

def save(path, value):
    with path.open("x") as stream:
        json.dump(value,stream,indent=2,sort_keys=True)
        stream.write("\n")

def validate_source(g):
    for name in ("native","pi"):
        cfg=(g/("build-"+name)/".config").read_text()
        for symbol in ("BPF_SYSCALL","SCHED_CLASS_EXT","DEBUG_INFO_BTF"):
            assert "CONFIG_"+symbol+"=y\n" in cfg,symbol
        for symbol in ("PROJ63_MUTEX_PI",):
            assert ("CONFIG_"+symbol+"=y\n" in cfg)==(name=="pi"),(name,symbol)

def main(a, mask=MASK, solo_description="one warmup and five measured batches of 32768 ordinary mutex_lock/unlock pairs per boot",
         workload_description="8 kernel trials/boot, same ordinary mutex. Original pthread convoy 8 workers, 1 hog, 1 lock, 2s, CS 20us, outside 4us, no pinning"):
    sys.path.insert(0,str(a.repo/"tests/proj63/mutex-vm"))
    from run import qemu_command
    g=a.images.resolve()
    if not a.pilot:validate_source(g)
    out=a.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    q,env,version=qemu_command(a.qemu_lab.resolve(),"tcg")
    q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
    q[q.index("-m")+1]="1536M"
    assert set(map(int,mask.split(",")))<=os.sched_getaffinity(0)
    img={arm:g/("build-pi" if arm in ("pi","both") else "build-native")/"arch/x86/boot/bzImage" for arm in ARMS}
    cpio=a.initrd.resolve()
    rows=[a.arms] if a.pilot else ROWS
    manifest=dict(id=uuid.uuid4().hex,utc=stamp(),pilot=a.pilot,profile=a.profile,rows=rows,
        solo=solo_description,kernel_sha={arm:sha(img[arm]) for arm in set(sum((list(r) for r in rows),[]))},
        initrd_sha=sha(cpio),harness_sha=sha(__file__),qemu=q,qemu_sha=sha(q[0]),qemu_version=version,
        host_cores=mask,host_uname=list(os.uname()),host_load_at_start=list(os.getloadavg()),
        args=workload_description)
    save(out/"manifest.json",manifest)
    for block,order in enumerate(rows,1):
        for arm in order:
            stem=f"{block:02d}-{arm}"
            bid=manifest["id"]+"-"+stem
            cmd=["taskset","-c",mask,*q,"-kernel",str(img[arm]),"-initrd",str(cpio),"-append",
                f"console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr clocksource=hpet route.arm={arm} route.profile={a.profile} route.id={bid}"]
            serial=out/(stem+".serial.txt")
            t=time.monotonic()
            meta=dict(arm=arm,block=block,boot_id=bid,utc=stamp(),cmd=cmd,loadavg=os.getloadavg())
            print(meta["utc"],stem,flush=True)
            with serial.open("xb") as log:
                try:
                    r=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=120)
                    meta["exit"]=r.returncode
                except subprocess.TimeoutExpired:
                    meta["exit"]="timeout"
            s=serial.read_text(errors="replace")
            meta.update(elapsed_s=time.monotonic()-t,sha256=sha(serial),end_utc=stamp(),
                attached="ROUTE_ATTACHED " in s,complete="ROUTE_DONE id="+bid+" " in s,
                errors=re.findall(r"Kernel panic[^\n]*|BUG:[^\n]*|WARNING:.*? at [^\n]*|ROUTE_ATTACH_FAILED[^\n]*",s))
            save(out/(stem+".json"),meta)
            print(stem,"complete",meta["complete"],"attach",meta["attached"],"diagnostic",meta["errors"][:1],flush=True)
            if not a.pilot and (meta["exit"]!=0 or not meta["complete"] or meta["errors"]):
                raise RuntimeError("Preserved failed boot "+stem)

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for k in ("repo","images","initrd","qemu-lab","out"):
        p.add_argument("--"+k,type=Path,required=True)
    p.add_argument("--profile",choices=("kernel","futex","mutex","legacy","none"),required=True)
    p.add_argument("--pilot",action="store_true")
    p.add_argument("--arms",nargs="+",choices=ARMS,default=ARMS)
    main(p.parse_args())
