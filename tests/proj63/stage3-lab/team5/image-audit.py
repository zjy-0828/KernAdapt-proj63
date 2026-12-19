#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only image and checkout audit for press03. Reuses the team6 x86 payload decoder."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

s=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(s/"team6"))
from review_joint import extract,need

rev = "748216cbba7e1cbdea5b6d04eac909ccd54116f2"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def tree(fn):
    return subprocess.check_output(["git","-C",str(s/"repo"),"show",rev+":tests/proj63/stage3/"+fn])


def audit(arm):
    p=s/("press03-"+arm)
    obj=p/"obj"
    x86=obj/"arch/x86/boot"
    need((p/"checkout").read_text().strip()==rev and not (p/"worktree").read_bytes(),arm+" rev")
    manifest={n:h for h,n in (line.split() for line in (p/"files.sha256").read_text().splitlines())}
    for name,h in manifest.items():
        need(sha((p/name).read_bytes())==h,arm+" "+name)
    for n in (".config","System.map","Module.symvers"):
        need(sha((obj/n).read_bytes())==manifest[n],arm+" "+n)
    need(manifest["ka3_pressure.c"]==sha(tree("pressure.c")),arm+" fixture")
    need(manifest["Makefile"]==sha((s/"candidate/Makefile.F").read_bytes()+b"obj-y += ka3_pressure.o\n"),arm+" overlay")
    for n in ("rwsem.c","rtmutex.c","rwbase_rt.c"):
        need(manifest[n]==sha((s/"joint03"/n).read_bytes()),arm+" lock code")
    members=subprocess.check_output(["ar","t","kernel/locking/built-in.a"],text=True,cwd=obj).splitlines()
    need([n for n in members if "ka3_" in n]==["kernel/locking/ka3_pressure.o"],arm+" archive")
    image=(p/"bzImage").read_bytes()
    need(image==(x86/"bzImage").read_bytes(),arm+" copied bzImage")
    cfg,payload,elf=extract(image)
    need(payload==(x86/"compressed/vmlinux.bin.gz").read_bytes(),arm+" compressed")
    need(elf==(x86/"compressed/vmlinux.bin").read_bytes(),arm+" ELF")
    need(cfg==(p/".config").read_bytes(),arm+" embedded .config")
    lines=cfg.decode().splitlines()
    keys="MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI".split()
    enabled="".join(str(int("CONFIG_PROJ63_"+k+"=y" in lines)) for k in keys)
    need(enabled=={"N":"00000","W":"01000","R":"01100"}[arm],arm+" physical bits")
    return dict(hashes=manifest,embedded=sha(cfg),payload=sha(payload),elf=sha(elf),
                fixture=sha((obj/"kernel/locking/ka3_pressure.o").read_bytes()),
                enabled=enabled,boot=(p/"boot-id").read_text().strip(),objects=members)


if __name__=="__main__":
    print(json.dumps(dict(revision=rev,original_stage=sha(tree("stage.sh")),
                     script_now=sha((s/"repo/tests/proj63/stage3/stage.sh").read_bytes()),
                     joint_extractor=sha((s/"team6/review_joint.py").read_bytes()),
                     build_rc=int((s/"logs/pb03.rc").read_text()),arms={a:audit(a) for a in "NWR"}),indent=2))
