"""Build-independent QEMU launch and archived serial replay. Retain every boot."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from judge import MODES, audit, ensure, write_csv

HERE = Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent / "mutex-vm"))
from run import qemu_command, sha

def write(path, data):
    path.write_text(json.dumps(data,indent=2)+"\n")

def launch(a,out):
    out.mkdir(parents=True,exist_ok=False)
    lab=a.lab.resolve()
    common,env,version=qemu_command(a.qemu_lab.resolve(),"tcg")
    common[common.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
    runs=[]
    inputs={str(f.relative_to(HERE.parents[2])):sha(f) for f in (list(HERE.glob("*.c"))+list(HERE.glob("*.py"))+[HERE/"build.sh", HERE/"guest-init", HERE/"initramfs.list"]+list((HERE.parents[2]/"kernel/patches/proj63").rglob("*.patch")))}
    manifest=dict(qemu=version,arch="x86_64",linux="6.18",modes=a.modes,pairs=a.pairs,fair=a.fair,order="alternating",lab=str(lab),inputs=inputs,boot_plan=[],images={},watchdog_s=a.timeout)
    for mode in a.modes:
        d=lab/("build-"+mode)
        subprocess.run(["sha256sum","-c","image.sha256"],cwd=d,check=True)
        cfg=out/(mode+".config")
        shutil.copyfile(d/".config",cfg)
        kr=d/"arch/x86/boot/bzImage"; rd=d/"initramfs.cpio"
        manifest["images"][mode]={"kernel":str(kr),"initrd":str(rd),"config_sha256":sha(cfg),"kernel_sha256":sha(kr),"initrd_sha256":sha(rd)}
    for round_no in range(1,a.pairs+1):
        for m in (a.modes if round_no%2 else a.modes[::-1]):
            runs.append(dict(stem=f"{round_no:02}-{m}",mode=m,fair=a.fair))
    manifest["boot_plan"]=runs
    write(out/"manifest.json",manifest)
    for run in runs:
        m=run["mode"]; stem=run["stem"]; image=manifest["images"][m]
        cmd=[*common,"-kernel",image["kernel"],"-initrd",image["initrd"],"-append","console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr"+(" proj63.fair=1" if a.fair else "")]
        meta=dict(**run,command=cmd,started=datetime.now(timezone.utc).isoformat())
        raw=out/(stem+".serial.txt"); start=time.monotonic()
        print("boot",stem,flush=True)
        with raw.open("wb") as f:
            try:
                proc=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=a.timeout)
                meta.update(status="exited",returncode=proc.returncode)
            except subprocess.TimeoutExpired:
                meta.update(status="watchdog",returncode=None)
        meta.update(elapsed_s=time.monotonic()-start,serial_sha256=sha(raw))
        write(out/(stem+".json"),meta)

def replay(out):
    manifest=json.loads((out/"manifest.json").read_text())
    modes=manifest["modes"]; pairs=manifest["pairs"]; fair=manifest["fair"]
    ensure(isinstance(pairs,int) and pairs>=1 and modes and len(modes)==len(set(modes)) and set(modes)<=set(MODES), "valid experiment modes and repetitions")
    ensure(set(modes)==set(manifest["images"]) and manifest["order"]=="alternating", "image inventory and order")
    ensure(not fair or set(modes)<={"debug","control"}, "supported fairness arm")
    expected=[dict(stem=f"{i:02}-{m}",mode=m,fair=fair) for i in range(1,pairs+1) for m in (modes if i%2 else modes[::-1])]
    ensure(expected == manifest["boot_plan"],"unique complete boot plan")
    boots=[]; counts=[]; queues=[]; readers=[]
    for run in manifest["boot_plan"]:
        m=run["mode"]; stem=run["stem"]; meta=json.loads((out/(stem+".json")).read_text())
        raw=out/(stem+".serial.txt"); cfg=out/(m+".config"); img=manifest["images"][m]
        try:
            ensure(all(meta[k]==run[k] for k in run), "assigned boot identity")
            ensure(meta["status"]=="exited" and meta["returncode"]==0, "watchdog/exit")
            ensure(img["config_sha256"]==sha(cfg) and meta["serial_sha256"]==sha(raw),"checksums")
            cmd=meta["command"]
            for flag,value in (("-kernel",img["kernel"]),("-initrd",img["initrd"]),("-smp","4,sockets=1,cores=4,threads=1"),("-accel","tcg")):
                ensure(cmd.count(flag)==1 and cmd[cmd.index(flag)+1]==value,flag)
            ensure(("proj63.fair=1" in cmd[cmd.index("-append")+1].split())==run["fair"],"guest mode")
            cc,qq,rr=audit(raw.read_text(errors="replace"),cfg.read_text(),m,run["fair"])
            counts.extend(dict(boot=stem,mode=m,**r) for r in cc)
            readers.extend(dict(boot=stem,mode=m,**r) for r in rr)
            queues.extend(dict(boot=stem,mode=m,**r) for r in qq)
            error=""
        except (ValueError,KeyError) as exc:
            error=str(exc)
        boots.append(dict(boot=stem,mode=m,valid=int(not error),status=meta["status"],elapsed_s=meta["elapsed_s"],error=error))
    write_csv(out/"boots.csv",boots); write_csv(out/"writers.csv",counts); write_csv(out/"queues.csv",queues); write_csv(out/"readers.csv",readers)
    if "debug" in manifest["images"] and "control" in manifest["images"]:
        on=set((out/"debug.config").read_text().splitlines()); off=set((out/"control.config").read_text().splitlines())
        ensure(on-off=={"CONFIG_PROJ63_READER_GROUP_PI=y"} and off-on=={"# CONFIG_PROJ63_READER_GROUP_PI is not set"},"sole experimental toggle")
        ensure(manifest["images"]["debug"]["initrd_sha256"]==manifest["images"]["control"]["initrd_sha256"],"same initrd")
    print(f"{sum(r['valid'] for r in boots)}/{len(boots)} valid"); return int(any(not r["valid"] for r in boots))

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out",type=Path,required=True); p.add_argument("--replay",action="store_true")
    p.add_argument("--lab",type=Path); p.add_argument("--qemu-lab",type=Path); p.add_argument("--fair",action="store_true")
    p.add_argument("--modes",nargs="+",choices=MODES,default=list(MODES)); p.add_argument("--pairs",type=int,default=1);p.add_argument("--timeout",type=int,default=100)
    a=p.parse_args()
    if not a.replay:
        if not a.lab or not a.qemu_lab or a.pairs < 1 or (a.fair and set(a.modes)-{"debug","control"}):
            p.error("supply lab/qemu-lab, positive pairs, and supported fairness modes")
        launch(a,a.out)
    sys.exit(replay(a.out))
