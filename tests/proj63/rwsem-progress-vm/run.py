"""Collect every boot of the four-CPU rwsem reader-grant verification guest."""
import argparse
import json
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command,sha
sys.path.insert(0,str(HERE.parent/"rwsem-progress-check"))
from judge import audit
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--lab",type=Path,required=True)
p.add_argument("--qemu-lab",type=Path,required=True)
p.add_argument("--mode",choices=("baseline","head","reclaim"),required=True)
p.add_argument("--out",type=Path,required=True)
p.add_argument("--boots",type=int,default=3)
a=p.parse_args()
if a.boots<1:p.error("positive boot count required")
a.out.mkdir(parents=True,exist_ok=False)
subprocess.run(["sha256sum","-c","inputs.sha256"],cwd=a.lab,check=True)
q,env,version=qemu_command(a.qemu_lab,"tcg")
q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
failed=0
for i in range(a.boots):
    bid=uuid.uuid4().hex
    cmd=[*q,"-kernel",str(a.lab/"build/arch/x86/boot/bzImage"),"-initrd",str(a.lab/"build/initramfs.cpio"),"-append",
         "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet proj63.rwsem_progress="+a.mode+" proj63.boot_id="+bid]
    raw=a.out/(bid+".serial.txt")
    meta=dict(index=i,mode=a.mode,command=cmd,version=version,boot_id=bid,input_sha=sha(a.lab/"inputs.sha256"))
    before=time.monotonic()
    with raw.open("xb") as f:
        try:meta["exit"]=subprocess.run(cmd,env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=75).returncode
        except subprocess.TimeoutExpired:meta["exit"]="watchdog"
    s=raw.read_text(errors="replace")
    meta.update(elapsed=time.monotonic()-before,serial_sha=sha(raw),valid=bool(meta["exit"]==0 and "P63PG done cases=" in s and "P63AR_BOOT id="+bid in s and "reboot: Power down" in s and not re.search(r"Kernel panic|BUG:|WARNING:.*at |possible circular locking|Oops:",s)))
    if meta["valid"]:
        try:
            _,meta["validated_phases"],meta["medium_observation_ns"]=audit(raw,a.mode,1,1)
        except (ValueError,AssertionError,RuntimeError,SystemExit) as error:
            meta.update(valid=False,judge_error=str(error))
    (a.out/(bid+".json")).write_text(json.dumps(meta,indent=2)+"\n")
    print(bid,meta["valid"],flush=True);failed+=not meta["valid"]
sys.exit(bool(failed))
