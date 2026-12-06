"""Paired action/sensor-only extension on one unchanged PI image and loader."""
import argparse,json,os,subprocess,sys,time,uuid
from pathlib import Path
from run_route import MASK,sha,stamp,save
ORDER=((0,1),(1,0),(1,0),(0,1))

def main(a):
    sys.path.insert(0,str(a.repo/"tests/proj63/mutex-vm"))
    from run import qemu_command
    out=a.out;out.mkdir(parents=True,exist_ok=False)
    q,env,ver=qemu_command(a.qemu_lab.resolve(),"tcg")
    q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1";q[q.index("-m")+1]="1536M"
    uid=uuid.uuid4().hex
    save(out/"manifest.json",dict(id=uid,order=ORDER,version=ver,start=stamp(),qemu_sha=sha(q[0]),initrd_sha=sha(a.cpio),
        kernel_sha=sha(a.kernel),harness_sha=sha(__file__),primary_goals=["action counts","convoy throughput & histogram p99","Jain","max wait"],cpus=MASK))
    for block,order in enumerate(ORDER,1):
        for sensor in order:
            stem=f"{block:02}-sensor{sensor}";bid=uid+"-"+stem
            cmd=["taskset","-c",MASK,*q,"-kernel",str(a.kernel.resolve()),"-initrd",str(a.cpio.resolve()),"-append",
               f"console=ttyS0,115200 rdinit=/init panic=1 oops=panic loglevel=7 nokaslr clocksource=hpet route.arm=both route.profile=futex route.id={bid} route.sensor={sensor}"]
            serial=out/(stem+".serial.txt")
            start=stamp()
            with serial.open("xb") as log:
                try: status=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,timeout=120).returncode
                except subprocess.TimeoutExpired:status="timeout"
            s=serial.read_text(errors="replace")
            valid=status==0 and f"ROUTE_SENSOR sensor={sensor}" in s and "ROUTE_ATTACHED ops=lockcoop" in s and f"ROUTE_DONE id={bid} arm=both active=enabled final=disabled" in s and s.count("reboot: Power down")==1
            save(out/(stem+".json"),dict(id=bid,sensor=sensor,block=block,start=start,end=stamp(),command=cmd,
                sha256=sha(serial),status=status,valid=valid))
            print(stem,valid,flush=True)
            if not valid:raise RuntimeError(stem)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("repo","kernel","cpio","qemu-lab","out"): p.add_argument("--"+k,type=Path,required=True)
    main(p.parse_args())
