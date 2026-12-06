#!/usr/bin/env python3
"""Cold-boot three-arm blocks and replay each original serial including failed attempts."""
import argparse
import csv
import json
from datetime import datetime,timezone
from pathlib import Path
import uuid
import shutil
import subprocess
import sys
from judge import audit,check
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command,sha

ARMS=("native","off","on")
ORDERS=(("native","off","on"),("off","on","native"),("on","native","off"),("on","off","native"),("off","native","on"),("native","on","off"))
APPEND="console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr proj63.auto_readers=1"
SMP="4,sockets=1,cores=4,threads=1"
def save(p,d):p.write_text(json.dumps(d,indent=2)+"\n")
def csvout(p,rows):
    if not rows: return
    with p.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)

def plan(blocks,arms):
    return [dict(stem=f"{i+1:02}-{arm}",arm=arm,block=i+1) for i in range(blocks) for arm in ORDERS[i%6] if arm in arms]

def launch(a):
    out=a.out;out.mkdir(parents=True,exist_ok=False)
    cmd,env,version=qemu_command(a.qemu_lab.resolve(),"tcg");cmd[cmd.index("-smp")+1]=SMP
    manifest=dict(run_id=uuid.uuid4().hex,blocks=a.blocks,arms=a.arms,append=APPEND,smp=SMP,qemu=version,timeout=a.timeout,images={},plan=plan(a.blocks,a.arms))
    for arm in a.arms:
        build=a.lab.resolve()/("build-"+arm);src=a.lab.resolve()/("source-"+("native" if arm=="native" else "patched"))
        subprocess.run(["sha256sum","-c","image.sha256"],cwd=build,check=True)
        shutil.copy(build/".config",out/(arm+".config"));k=build/"arch/x86/boot/bzImage";r=build/"initramfs.cpio"
        manifest["images"][arm]=dict(kernel=str(k),initrd=str(r),image_sha=sha(k),config_sha=sha(build/".config"),initrd_sha=sha(r),
            kernel_release=(build/"include/config/kernel.release").read_text().strip(),source_hashes={p:sha(src/p) for p in ("kernel/locking/proj63_auto_readers.c","kernel/locking/rwsem.c","kernel/locking/rwbase_rt.c","kernel/sys.c","include/linux/rwsem.h","kernel/Kconfig.locks","kernel/locking/Makefile")})
    save(out/"manifest.json",manifest)
    for rec in manifest["plan"]:
        arm=rec["arm"]; stem=rec["stem"]; im=manifest["images"][arm]; boot_arg=APPEND+" proj63.boot_id="+manifest["run_id"]+"-"+stem; c=[*cmd,"-kernel",im["kernel"],"-initrd",im["initrd"],"-append",boot_arg]
        raw=out/(stem+".serial.txt");meta=dict(**rec,command=c,start_utc=datetime.now(timezone.utc).isoformat())
        print("boot",stem,flush=True)
        with raw.open("wb") as f:
            try:
                p=subprocess.run(c,env=env,stdout=f,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,timeout=a.timeout)
                meta.update(status="exited",exit=p.returncode)
            except subprocess.TimeoutExpired:meta.update(status="watchdog",exit=None)
        meta["serial_sha"]=sha(raw);save(out/(stem+".json"),meta)

def replay(out,expect_blocks=None,expect_arms=None):
    m=json.loads((out/"manifest.json").read_text());arms=m["arms"]
    check(expect_blocks is None or m["blocks"]==expect_blocks,"required block count")
    check(expect_arms is None or set(arms)==set(expect_arms),"required arm inventory")
    check(len(m["run_id"])==32 and all(c in "0123456789abcdef" for c in m["run_id"]),"run identity")
    check(len(arms)>0 and len(arms)==len(set(arms)) and set(arms)<=set(ARMS) and m["blocks"]>0,"arm set/blocks")
    check(m["plan"]==plan(m["blocks"],arms) and set(arms)==set(m["images"]),"complete unique block order")
    check(m["smp"]==SMP and m["append"]==APPEND,"controlled boot")
    configs={}
    for arm in arms:
        cfg=out/(arm+".config");configs[arm]=set(cfg.read_text().splitlines()); im=m["images"][arm]
        check(sha(cfg)==im["config_sha"],"configuration integrity")
        need=("PROJ63_AUTO_READER_VM_TEST","DETECT_HUNG_TASK_BLOCKER","DEBUG_RWSEMS","DEBUG_ATOMIC_SLEEP","PROVE_LOCKING","PREEMPT","SMP")
        check(all(f"CONFIG_{k}=y" in configs[arm] for k in need) and "CONFIG_NR_CPUS=4" in configs[arm],"instrumentation configuration")
        check(("CONFIG_PROJ63_RWSEM_PI=y" in configs[arm])==(arm!="native") and ("CONFIG_PROJ63_RWSEM_READER_PI=y" in configs[arm])==(arm=="on"),"arm actual toggles")
    if {"off","on"}<=set(arms):
        x,y=configs["off"],configs["on"]
        check(y-x=={"CONFIG_PROJ63_RWSEM_READER_PI=y"} and x-y=={"# CONFIG_PROJ63_RWSEM_READER_PI is not set"},"sole off/on toggle")
        check(m["images"]["off"]["source_hashes"]==m["images"]["on"]["source_hashes"],"identical patched sources")
    check(len({im["source_hashes"]["kernel/locking/proj63_auto_readers.c"] for im in m["images"].values()})==1 and len({im["initrd_sha"] for im in m["images"].values()})==1,"identical fixture and initrd")
    boots=[];phases=[];serials=set()
    for rec in m["plan"]:
        arm=rec["arm"]; stem=rec["stem"];raw=out/(stem+".serial.txt"); im=m["images"][arm]
        meta=json.loads((out/(stem+".json")).read_text());text=raw.read_text(errors="replace")
        try:
            check(all(meta[k]==v for k,v in rec.items()) and meta["status"]=="exited" and meta["exit"]==0 and meta["serial_sha"]==sha(raw),"boot identity/exit/hash")
            check(meta["serial_sha"] not in serials,"duplicate serial across cold boots")
            serials.add(meta["serial_sha"])
            boot_id=m["run_id"]+"-"+stem
            check(text.count("P63AR_BOOT id="+boot_id+"\n")==1,"guest confirms assigned launch ID")
            cmd=meta["command"]
            for flag,val in (("-kernel",im["kernel"]),("-initrd",im["initrd"]),("-smp",SMP),("-accel","tcg"),("-append",APPEND+" proj63.boot_id="+boot_id)):
                check(cmd.count(flag)==1 and cmd[cmd.index(flag)+1]==val,"actual command")
            check(text.count("P63AR_UTS changed=proj63-reader-uts restored=1")==1 and text.count(f"P63_GUEST release={im['kernel_release']} online=0-3")==1 and text.count("P63_POWEROFF")==1 and text.count("reboot: Power down")==1,"PID1/poweroff")
            rows=audit(text,arm,im["kernel_release"])
            phases.extend(dict(boot=stem,block=rec["block"],**r) for r in rows);err=""
        except (ValueError,KeyError) as e:err=str(e)
        boots.append(dict(**rec,valid=int(not err),error=err))
    csvout(out/"boots.csv",boots);csvout(out/"phases.csv",phases)
    print(f"{sum(r['valid'] for r in boots)}/{len(boots)} valid")
    return int(any(not r["valid"] for r in boots))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--out",type=Path,required=True);p.add_argument("--replay",action="store_true")
    p.add_argument("--lab",type=Path);p.add_argument("--qemu-lab",type=Path);p.add_argument("--arms",choices=ARMS,nargs="+",default=list(ARMS));p.add_argument("--blocks",type=int,default=6);p.add_argument("--timeout",type=int,default=80);p.add_argument("--expect-blocks",type=int);p.add_argument("--expect-arms",nargs="+",choices=ARMS);a=p.parse_args()
    if not a.replay:
        if not a.lab or not a.qemu_lab or a.blocks<1 or len(a.arms)!=len(set(a.arms)): p.error("supply lab, qemu-lab, unique arms and positive blocks")
        launch(a)
    sys.exit(replay(a.out,a.expect_blocks,a.expect_arms))
