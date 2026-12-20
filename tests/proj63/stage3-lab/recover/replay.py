#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Replay successes, rerun only rejected transport records. No relaxed serial checks."""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("lab",type=Path)
p.add_argument("--group",choices=("backend","combined"),required=True)
p.add_argument("--run",action="store_true")
p.add_argument("--through",type=int)
a = p.parse_args()
s=a.lab.resolve()
d=s/"legacy01"
sys.path.insert(0,str(s/"repo/tests/proj63/stage3"))
sys.path.insert(0,str(s/"team3/backend"))
from guest import boot, digest
from legacy import sequence, need, verify, v5
import backend as ka

pins={"old":"4b6df122deb62d78fdf2b17881b9c865e677f9cfae6951f0adb4a25fe8c757e7",
      "v5":"fb2784805d1201a48a699e78be68460fccb96840862b7ee1b0928e83bd5815ef",
      "rt":"ccb65558fa9399590b3a29dbd426109311e9fcb94eb5a224c33d736506de1e5f"}
for name,h in pins.items():
    need(digest(d/"framed"/(name+".cpio")) == h,name)
need(digest(s/"busy.cpio") == ka.BUSY,"original ramdisk")
need(digest(Path(ka.__file__)) == "2b932715c90b6f8a9cc653fe8f5ea5795a9f8b09df453cc8dd435ad720991f2f","original #15 checks")
if a.run:
    need(os.path.samefile("/proc/self/fd/9",Path.home()/".cache/kernadapt-proj63/host-heavy.lock"),"host lease")
    fcntl.flock(9,fcntl.LOCK_EX|fcntl.LOCK_NB)

def do_boot(out,bz,rd,n,params,tags):
    if not out.exists() and a.run:
        with contextlib.redirect_stdout(sys.stderr):
            boot(out,bz,rd,n,params,tags,120)
    need(out.is_dir(),str(out))

def replay_combined():
    records=[]
    intervals=[]
    v5.verify_identity()
    failed=d/"boots/v5-01-A/serial.log"
    need(digest(failed)=="5fde2ee27913ce27a65a1f54548b4b2605a0d7e308b2e192a104ac3c0f85caeb","old failed frame")
    try:
        v5.audit(failed.read_bytes(),"A")
    except v5.AuditError as err:
        need("malformed" in str(err),"unexpected rejection")
    else:
        raise ValueError("old corrupted frame must fail")
    for arm in ("off","on","A","B"):
        for manifest in ("files.sha256","ramdisks.sha256"):
            subprocess.run(["sha256sum","--quiet","-c",manifest],cwd=d/arm,check=True)
    for idx,(mode,i,g,n,params,tags) in enumerate(sequence(),1):
        if a.through and idx>a.through:
            break
        key=f"{mode}-{i:02}-{g}"
        out=d/("retries" if key=="v5-01-A" else "boots")/key
        bz=d/g/"bzImage"
        rd=s/"busy.cpio"
        if mode=="v5" or (mode=="old" and i>1):
            rd=d/"framed"/f"{mode}.cpio"
        elif mode=="old":
            rd=d/g/"old.cpio"
        do_boot(out,bz,rd,n,params,tags)
        r=verify(out,bz,rd,n,params,tags,mode,g)
        clock=ka.load(out/"monotonic.json")
        need(clock["boot"]==ka.load(out/"result.json")["boot"] and clock["clock"]=="CLOCK_MONOTONIC"
             and 0<clock["end"]-clock["start"]<=120*10**9,"monotonic")
        need(not intervals or (intervals[-1]["boot"]==clock["boot"] and
                                intervals[-1]["end"]<clock["start"]),"overlap")
        intervals.append(clock)
        records.append(r)
    need(len(records)==(a.through or 72),"incomplete original plan")
    return records

def replay_backend():
    base=s/"team3/backend/b01"
    records=[]
    images={}
    for arm in ("gate","progress","observe","base","rt"):
        lab=base/arm
        images[arm]=kernel=ka.verify_build(lab,arm)
        if arm=="rt":
            need(kernel=="6a3117cb7c61db671faf699a04ff2baf6f9090f9c63326efbdca00c9354507e3","RT input")
            r=lab/"boots/b01-rt-01"
            try:
                ka.serial((r/"serial.log").read_text(),"rt",r.name,ka.load(r/"result.json")["cmd"][-1])
            except ValueError as err:
                need(str(err)=="incomplete serial","old RT frame")
            else:
                raise ValueError("old RT frame must remain rejected")
        for i in range(1,(a.through if arm=="rt" and a.through else 20)+1):
            tag=f"b01-{arm}-{i:02}" if arm!="rt" else f"rt02-rt-{i:02}"
            g=lab/"boots"/tag
            params="ka15="+tag
            required=[f"KA15 END arm={arm} id={tag} rounds=1000 clean=1 lockdep=1","KA_GUEST_DONE"]
            rd=s/"busy.cpio" if arm!="rt" else d/"framed/rt.cpio"
            if arm=="rt":
                do_boot(g,lab/"bzImage",rd,4,params,required)
            need(ka.load(g/"identity.json")["cmd"][-3]==str(rd),tag)
            old=ka.BUSY
            try:
                # Use the fixed release marker delay only in this RT initramfs.
                if arm=="rt":
                    ka.BUSY=pins["rt"]
                row=ka.verify_guest(g,arm,kernel,params,required)
            finally:
                ka.BUSY=old
            row["initrd"]=digest(rd)
            records.append(row)
    need(len({x["serial"] for x in records})==len(records)==80+(a.through or 20),"serial set")
    times=sorted((x["clock"]["start"],x["clock"]["end"]) for x in records)
    need(len({x["clock"]["boot"] for x in records})==1 and
         all(l[1]<r[0] for l,r in zip(times,times[1:])),"QMP interval")
    return dict(boots=len(records),images=images,rejected=["b01-rt-01"],records=records)

result=replay_backend() if a.group=="backend" else replay_combined()
print(json.dumps(result,indent=2,sort_keys=True))
