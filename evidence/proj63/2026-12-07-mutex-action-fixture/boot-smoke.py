"""Boot the read-only observer on the archived PI kernel in QEMU TCG."""
import argparse,json,subprocess,sys
from pathlib import Path
HERE=Path("/home/zhoujingyi/KernAdapt-proj63-development/tests/proj63/route-mutex-action")
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command,sha
from audit import verify
p=argparse.ArgumentParser(description=__doc__)
for name in ("kernel","initrd","qemu-lab","out"):p.add_argument("--"+name,type=Path,required=True)
p.add_argument("--pi",type=int,choices=[0,1],required=True)
a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
q,env,v=qemu_command(a.qemu_lab.resolve(),"tcg")
q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
q[q.index("-m")+1]="1536M"
q+=["-kernel",str(a.kernel.resolve()),"-initrd",str(a.initrd.resolve()),"-append","console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet"]
meta=dict(qemu=v,command=q,kernel_sha=sha(a.kernel),initrd_sha=sha(a.initrd))
raw=a.out/"serial.txt"
with raw.open("xb") as f:
    try:meta["exit"]=subprocess.run(q,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=110).returncode
    except subprocess.TimeoutExpired:meta["exit"]="watchdog"
meta["serial_sha"]=sha(raw)
try:
    if meta["exit"]!=0:raise ValueError(str(meta["exit"]))
    text=raw.read_text(errors="replace");assert "ACTION_SMOKE before=enabled ops=lockcoop" in text and "ACTION_SMOKE after=enabled ops=lockcoop" in text and "ACTION_SMOKE final=disabled" in text
    rows,ws=verify(raw,a.pi);meta.update(valid=True,trials=len(rows),events=len(ws))
except (ValueError,KeyError,AssertionError) as exc:meta.update(valid=False,error=str(exc))
(a.out/"boot.json").write_text(json.dumps(meta,indent=2)+"\n")
print(meta.get("error",f"{meta.get('trials',0)} verified edges"))
sys.exit(not meta["valid"])
