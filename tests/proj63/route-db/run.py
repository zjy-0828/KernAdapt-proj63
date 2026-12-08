"""Run sequential MariaDB cold boots with a single common initramfs."""
import argparse, hashlib, json, os, platform, subprocess, sys, time
from pathlib import Path
from datetime import datetime, timezone
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
import importlib.util
spec=importlib.util.spec_from_file_location("mutex_guest_support",HERE.parent/"mutex-vm"/"run.py")
support=importlib.util.module_from_spec(spec)
spec.loader.exec_module(support)
qemu_command,sha=support.qemu_command,support.sha

ARMS=("plain","coop","pi","both","legacy","sensor")
def utc(): return datetime.now(timezone.utc).isoformat()
def trial(out,tag,arm,initrd,kernel_lab,lab,hostcpus, *, kernel_override=None, accel="tcg"):
    folder=out/tag
    folder.mkdir()
    kernel = kernel_override or kernel_lab/("build-native" if arm in ("plain","coop") else "build-mutex-only")/"arch/x86/boot/bzImage"
    q,env,version=qemu_command(lab,accel)
    q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
    q[q.index("-m")+1]="1536M"
    ident=out.name+"-"+tag
    cmd=[*q,"-kernel",str(kernel),"-initrd",str(initrd),"-append",
         f"console=ttyS0,115200 loglevel=6 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet db.arm={arm} db.id={ident}"]
    raw=folder/"serial.txt"
    meta={"start":utc(),"tag":tag,"arm":arm,"id":ident,"qemu":version,"argv":cmd,
          "hostcpus":hostcpus,"image_sha256":sha(kernel),"initrd_sha256":sha(initrd)}
    start=time.monotonic()
    with raw.open("xb") as f:
        try:rc=subprocess.run(["taskset","-c",hostcpus,*cmd],env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=140).returncode
        except subprocess.TimeoutExpired:rc="timeout"
    text=raw.read_text(errors="replace")
    meta.update(end=utc(),wall_seconds=time.monotonic()-start,rc=rc,serial_sha256=sha(raw))
    meta["valid"]=rc==0 and f"P63DB_DONE id={ident} arm={arm} " in text and "P63DB_FAIL" not in text and "reboot: Power down" in text
    (folder/"boot.json").write_text(json.dumps(meta,indent=2)+"\n")
    print(tag,meta["valid"],round(meta["wall_seconds"],2),flush=True)
    if not meta["valid"]:raise RuntimeError(str(raw))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("initrd",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("--kernel-lab",type=Path,default=Path("/home/zhoujingyi/proj63-vm-stage1/route-mutex-action-r1"))
    p.add_argument("--qemu-lab",type=Path,default=Path("/home/zhoujingyi/proj63-vm-stage1"))
    p.add_argument("--cpus",default="12,14,16,18")
    p.add_argument("--pilot",nargs="+",choices=(*ARMS,"trace"))
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    # Even-order Williams design: all six positions and all directed predecessors.
    order=[0,1,5,2,4,3]
    planned=[list(a.pilot)] if a.pilot else [[ARMS[(j+i)%6] for j in order] for i in range(6)]
    (a.out/"plan.json").write_text(json.dumps(dict(utc=utc(),rows=planned,cpus=a.cpus,source=sha(Path(__file__)),initrd=sha(a.initrd),host=platform.platform()),indent=2)+"\n")
    for bi,block in enumerate(planned,1):
        for pos,arm in enumerate(block,1):
            trial(a.out,f"{bi:02d}-{pos:02d}-{arm}",arm,a.initrd.resolve(),a.kernel_lab,a.qemu_lab,a.cpus)
if __name__=="__main__":main()
