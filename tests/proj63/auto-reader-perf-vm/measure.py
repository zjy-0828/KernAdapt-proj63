#!/usr/bin/env python3
"""Freeze, run, or independently replay a single three-arm QEMU performance batch."""
import argparse
import fcntl
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import uuid
from datetime import datetime,timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command,sha
from stats import PROTOCOL, decode, summarize, save_csv

ARMS=("native","off","on")
PERM=(("native","off","on"),("on","off","native"),
      ("off","on","native"),("native","on","off"),
      ("on","native","off"),("off","native","on"))
CPUS=(12,14,16,18,20,22)
SMP="6,sockets=1,cores=6,threads=1"
APPEND="console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.reader_perf=1"
def check(ok,why):
    if not ok: raise ValueError(why)
def utc(): return datetime.now(timezone.utc).isoformat()
def dump(path,x): path.write_text(json.dumps(x,sort_keys=True,indent=2)+"\n")
def boot_plan(blocks):
    return [dict(stem=f"{b+1:02}-{arm}",block=b+1,arm=arm) for b in range(blocks) for arm in PERM[b%6]]

def read_freeze(out):
    mpath=out/"protocol.json"
    check((out/"protocol.sha256").read_text().split()==[sha(mpath),"protocol.json"],"frozen protocol hash")
    return json.loads(mpath.read_text())

def topology(cpus):
    result={}
    for n in cpus:
        root=Path(f"/sys/devices/system/cpu/cpu{n}/topology")
        result[str(n)]={k:(root/k).read_text().strip() for k in ("core_id","physical_package_id","thread_siblings_list")}
    return result

def validate_protocol(out,m,expected_blocks=None,expected_purpose=None):
    blocks=m["blocks"];purpose=m["purpose"]
    check(purpose in ("pilot","formal","independent") and 1<=blocks and (purpose=="pilot" or blocks==12),"twelve complete balanced blocks per measured batch")
    check(expected_blocks is None or blocks==expected_blocks,"expected block count")
    check(expected_purpose is None or purpose==expected_purpose,"expected batch purpose")
    check(m["boot_plan"]==boot_plan(blocks) and set(m["images"])==set(ARMS),"complete unique boot plan / images")
    check(re.fullmatch("[0-9a-f]{32}",m["run_id"]) and m["protocol"]==PROTOCOL,"run identity / preregistered metrics")
    check(m["timeout_s"]>0 and (m["append"],m["smp"],m["cpus"])==(APPEND,SMP,list(CPUS)),"frozen guest/host CPU protocol")
    top=m["host_topology"]
    check(len({(top[str(n)]["physical_package_id"],top[str(n)]["core_id"]) for n in CPUS})==6,"six distinct host cores")
    imgs=m["images"];cfg={}
    if "stack" in m: check(m["stack"]==patch_stack(out),"frozen patch stack")
    if "host_lscpu_sha" in m: check(sha(out/"host-lscpu.txt")==m["host_lscpu_sha"],"host CPU record")
    check(sha(out/"inputs.sha256")==m["build_inputs_sha"] and sha(out/"compiler.txt")==m["compiler_sha"],"build inputs/compiler")
    q=m["qemu_args"]
    check(q[q.index("-smp")+1]==SMP and q[q.index("-accel")+1]=="tcg" and q[q.index("-nic")+1]=="none", "frozen topology / acceleration / network")
    for arm in ARMS:
        conf=out/(arm+".config");im=imgs[arm]
        check(sha(conf)==im["config_sha"],"configuration hash "+arm)
        cfg[arm]=set(conf.read_text().splitlines())
        enabled=lambda k: "CONFIG_"+k+"=y" in cfg[arm]
        check(enabled("SMP") and enabled("PREEMPT") and "CONFIG_NR_CPUS=6" in cfg[arm],"SMP/PREEMPT")
        check(not any(enabled(n) for n in ("PREEMPT_RT","PROVE_LOCKING","LOCK_STAT","DEBUG_RWSEMS","DEBUG_RT_MUTEXES","DEBUG_MUTEXES","SCHED_PROXY_EXEC","SCHED_CLASS_EXT","FTRACE","RING_BUFFER","RING_BUFFER_BENCHMARK","DEBUG_PREEMPT","LOCKDEP")),"no lock instrumentation or proxy mode during timing")
        check(enabled("PROJ63_RWSEM_PI")== (arm!="native") and enabled("PROJ63_RWSEM_READER_PI")== (arm=="on"),"kernel arm configuration")
    off,on=cfg["off"],cfg["on"]
    check(on-off=={"CONFIG_PROJ63_RWSEM_READER_PI=y"} and off-on=={"# CONFIG_PROJ63_RWSEM_READER_PI is not set"},"sole patched arm toggle")
    def effective(lines):
        cfg={}
        for line in lines:
            f=re.fullmatch(r"CONFIG_(\w+)=(.+)",line)
            if f and not f[1].startswith("PROJ63_") and f[2]!="n": cfg[f[1]]=f[2]
        return cfg
    native_effective=effective(cfg["native"]); off_effective=effective(off)
    check(native_effective==off_effective, "extra unified config diff: "+str(set(native_effective.items())^set(off_effective.items())))
    check(imgs["on"]["sources"]==imgs["off"]["sources"],"identical patched sources")
    check(len({im["fixture_sha"] for im in imgs.values()})==1 and len({im["initrd_sha"] for im in imgs.values()})==1 and all(im["fixture_sha"]==m["measurement_sources"]["fixture.c"] for im in imgs.values()) and len({im["kernel_sha"] for im in imgs.values()})==3,"image, initramfs, fixture identities")

def patch_stack(out):
    patches={}
    for line in (out/"inputs.sha256").read_text().splitlines():
        digest,name=line.split(None,1)
        name=Path(name.lstrip("* ")).name
        if name.endswith(".patch"):
            check(name not in patches and re.fullmatch(r"[a-f0-9]{64}",digest),"unique patch identity")
            patches[name]=digest
    base={"ordinary-rwsem-pi.patch","rwsem-reader-pi.patch"}
    variants={"original":set(),"reader-only":{"rwsem-reader-fast.patch"},
              "writer-only":{"rwsem-writer-progress.patch"},
              "optimized":{"rwsem-reader-fast.patch","rwsem-writer-progress.patch"}}
    modes=[name for name,more in variants.items() if set(patches)==base|more]
    check(len(modes)==1,"unknown patch stack "+str(sorted(patches)))
    return dict(name=modes[0],patches=patches)

def freeze(a):
    out=a.out;out.mkdir(parents=True,exist_ok=False);lab=a.lab.resolve()
    q,env,version=qemu_command(a.qemu_lab.resolve(),"tcg")
    q[q.index("-smp")+1]=SMP
    (out/"host-lscpu.txt").write_text(subprocess.check_output(["lscpu"],text=True))
    check(set(CPUS)<=os.sched_getaffinity(0),"host CPU mask unavailable")
    imgs={}
    for name in ("inputs.sha256","compiler.txt"):
        shutil.copyfile(lab/name,out/name)
    for arm in ARMS:
        b=lab/("build-"+arm)
        subprocess.run(["sha256sum","-c","image.sha256"],cwd=b,check=True)
        conf=b/".config";shutil.copyfile(conf,out/(arm+".config"))
        src=(b/"source").resolve()
        check(src.is_dir(),"Kbuild source link "+arm)
        k=b/"arch/x86/boot/bzImage";r=b/"initramfs.cpio"
        fx=list((src/"kernel/locking").glob("*reader*perf*.c"))
        check(len(fx)==1,"compiled performance fixture source "+str(fx))
        imgs[arm]=dict(kernel=str(k),initrd=str(r),kernel_sha=sha(k),initrd_sha=sha(r),config_sha=sha(conf),
            release=(b/"include/config/kernel.release").read_text().strip(),fixture_sha=sha(fx[0]),fixture_name=fx[0].name,
            sources={n:sha(src/n) for n in ("kernel/locking/rwsem.c","kernel/locking/rwbase_rt.c","include/linux/rwsem.h","kernel/sys.c","kernel/locking/Makefile","kernel/Kconfig.locks")})
    repo=HERE.parents[2]
    # An exported source tree still identifies all measured inputs by content hash.
    git_head = None
    if (repo / ".git").exists():
        git_head = subprocess.check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip()
    stack=patch_stack(out)
    check(a.stack is None or a.stack==stack["name"],"expected patch stack")
    m=dict(stack=stack,git_head=git_head,
           build_inputs_sha=sha(out/"inputs.sha256"),compiler_sha=sha(out/"compiler.txt"),
           qemu_sha=sha(Path(q[0])),bios_sha=sha(Path(q[q.index("-bios")+1])) if "-bios" in q else None,version=1,purpose=a.purpose,run_id=uuid.uuid4().hex,blocks=a.blocks,protocol=PROTOCOL,
           host_cpus_allowed=sorted(os.sched_getaffinity(0)),cpus=list(CPUS),host_topology=topology(CPUS),
           host_lscpu_sha=sha(out/"host-lscpu.txt"),host_uname=list(platform.uname()),host_loadavg_at_freeze=os.getloadavg(),qemu_version=version,
           qemu_args=q,qemu_lab=str(a.qemu_lab.resolve()),images=imgs,boot_plan=boot_plan(a.blocks),
           timeout_s=a.timeout,smp=SMP,append=APPEND,created_utc=utc(),lab=str(lab),
           measurement_sources={n:sha(HERE/n) for n in ("fixture.c","build.sh","guest-init","stats.py","measure.py")})
    validate_protocol(out,m)
    dump(out/"protocol.json",m)
    (out/"protocol.sha256").write_text(sha(out/"protocol.json")+"  protocol.json\n")
    print("Frozen",m["purpose"],m["blocks"],"blocks",sha(out/"protocol.json"),flush=True)

def command(m,rec):
    im=m["images"][rec["arm"]];launch=m["run_id"]+"-"+rec["stem"]
    return ["taskset","-c",",".join(map(str,m["cpus"])),*m["qemu_args"],"-kernel",im["kernel"],"-initrd",im["initrd"],"-append",m["append"]+" proj63.boot_id="+launch]

def run(out):
    m=read_freeze(out);validate_protocol(out,m)
    lock=(Path(m["lab"])/"timing.lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    check(topology(CPUS)==m["host_topology"] and set(CPUS)<=os.sched_getaffinity(0),"host topology or allowed mask changed")
    q=m["qemu_args"]
    check(sha(Path(q[0]))==m["qemu_sha"] and ("-bios" not in q or sha(Path(q[q.index("-bios")+1]))==m["bios_sha"]),"QEMU or firmware changed")
    for n,h in m["measurement_sources"].items():
        check(sha(HERE/n)==h,"code changed after freeze: "+n)
    for im in m["images"].values():
        check(sha(Path(im["kernel"]))==im["kernel_sha"] and sha(Path(im["initrd"]))==im["initrd_sha"],"frozen kernel/initrd changed")
    check(not any(out.glob("*.serial.txt")) and not (out/"started.json").exists(),"never overwrite a started batch")
    _,env,version=qemu_command(Path(m["qemu_lab"]),"tcg");check(version==m["qemu_version"],"QEMU version changed")
    dump(out/"started.json",dict(utc=utc(),protocol_sha=sha(out/"protocol.json")))
    for i,rec in enumerate(m["boot_plan"],1):
        stem=rec["stem"]; q=command(m,rec);start=time.monotonic()
        meta=dict(**rec,index=i,command=q,utc_start=utc(),loadavg=os.getloadavg(),status="running",protocol_sha=sha(out/"protocol.json"))
        raw=out/(stem+".serial.txt");mp=out/(stem+".json");dump(mp,meta)
        print("boot",i,stem,flush=True)
        with raw.open("xb") as stream:
            try:
                p=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,timeout=m["timeout_s"])
                meta.update(status="exited",exit=p.returncode)
            except subprocess.TimeoutExpired: meta.update(status="watchdog",exit=None)
            except OSError as e: meta.update(status="launch_error",exit=None,error=str(e))
        meta.update(elapsed_s=time.monotonic()-start,utc_end=utc(),serial_sha=sha(raw));dump(mp,meta)
    return replay(out)

def replay(out,blocks=None,purpose=None):
    m=read_freeze(out);validate_protocol(out,m,blocks,purpose)
    started=json.loads((out/"started.json").read_text())
    check(started["protocol_sha"]==sha(out/"protocol.json") and started["utc"]>=m["created_utc"],"batch start provenance")
    prev_end=started["utc"]
    seen=set();boots=[];data=[]
    for i,rec in enumerate(m["boot_plan"],1):
        stem=rec["stem"];raw=out/(stem+".serial.txt");mp=out/(stem+".json")
        try:
            meta=json.loads(mp.read_text());check(all(meta[k]==v for k,v in rec.items()) and meta["index"]==i and meta["command"]==command(m,rec),"boot ordering / exact command")
            check(meta["protocol_sha"]==sha(out/"protocol.json") and meta["status"]=="exited" and meta["exit"]==0,"guest timeout / failure")
            check(prev_end<=meta["utc_start"]<=meta["utc_end"] and 0<meta["elapsed_s"]<=m["timeout_s"]+10,"sequential boot timing")
            prev_end=meta["utc_end"]
            digest=sha(raw);check(digest==meta["serial_sha"] and digest not in seen,"serial identity / reuse");seen.add(digest)
            s=raw.read_text(errors="replace")
            if re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |soft lockup|rcu: .*detected stalls|possible circular locking|inconsistent lock state",s,re.I):raise ValueError("kernel diagnostic")
            check(s.count("reboot: Power down")==1,"shutdown")
            payload=decode(s,m,rec)
            data.append((rec,payload))
            error=""
        except (ValueError,OSError,KeyError,IndexError) as e: error=str(e)
        boots.append(dict(**rec,valid=int(not error),error=error))
    save_csv(out/"boots.csv",boots)
    if all(x["valid"] for x in boots): summarize(out,data,m)
    print(f"{sum(x['valid'] for x in boots)}/{len(boots)} valid boots",flush=True)
    return int(any(not r["valid"] for r in boots))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    action=p.add_mutually_exclusive_group(required=True)
    action.add_argument("--freeze",action="store_true");action.add_argument("--run",action="store_true");action.add_argument("--replay",action="store_true")
    p.add_argument("--out",type=Path,required=True);p.add_argument("--lab",type=Path);p.add_argument("--qemu-lab",type=Path)
    p.add_argument("--stack",choices=["original","writer-only","reader-only","optimized"],help="require this build profile at freeze")
    p.add_argument("--purpose",choices=["pilot","formal","independent"]);p.add_argument("--blocks",type=int)
    p.add_argument("--timeout",type=int,default=90)
    a=p.parse_args()
    if a.freeze:
        if not a.lab or not a.qemu_lab or not a.purpose or not a.blocks: p.error("freeze requires lab/qemu-lab/purpose/blocks")
        freeze(a)
    elif a.run:sys.exit(run(a.out))
    else:sys.exit(replay(a.out,a.blocks,a.purpose))
