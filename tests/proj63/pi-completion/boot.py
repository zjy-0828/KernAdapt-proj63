"""Cold boot each requested comparison arm, preserving all serial output."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mutex-vm"))
from run import qemu_command  # noqa: E402

def digest(path):
    with path.open("rb") as f:
        return hashlib.sha256(f.read()).hexdigest()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("lab", "kernel", "base", "generator", "fixture", "candidate", "senior", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--trial", type=Path)
    parser.add_argument("--progress",type=Path)
    parser.add_argument("--prog-stats",type=Path)
    parser.add_argument("--next",type=Path)
    parser.add_argument("--groups", nargs="+", default=["BCDE"])
    parser.add_argument("--cpus", default="0,2,4,6")
    parser.add_argument("--repeat-policy", action="store_true", help="diagnostic: reset H policy on every request")
    parser.add_argument("--settle-clock", action="store_true", help="diagnostic: let guest finish clocksource selection before measurement")
    parser.add_argument("--host-accounting", action="store_true", help="snapshot WSL host accounting outside each guest run")
    a = parser.parse_args()
    a.out.mkdir()
    spec = a.out / "list"
    files = dict(init=HERE/"init", fixture=a.fixture, candidate=a.candidate, senior=a.senior)
    if a.trial: files["trial"]=a.trial
    if a.progress: files["progress"]=a.progress
    if a.prog_stats: files["prog-stats"]=a.prog_stats
    if a.next: files["next"]=a.next
    spec.write_text("".join(f"file /{name} {path.resolve()} 0755 0 0\n" for name,path in files.items()))
    image = a.out / "guest.cpio"
    with image.open("xb") as target, a.base.open("rb") as base:
        shutil.copyfileobj(base, target)
        subprocess.run([a.generator, "-t", "0", spec], check=True, stdout=target)
    inputs = {k:digest(v) for k,v in dict(files, kernel=a.kernel, image=image, base=a.base).items()}
    (a.out/"plan.json").write_text(json.dumps(dict(inputs=inputs, groups=a.groups, cpus=a.cpus), indent=2))
    failed = False
    for block,group in enumerate(a.groups,1):
        for pos,arm in enumerate(group,1):
            tag = f"{block:02}-{pos}-{arm}"
            cmd,env,version = qemu_command(a.lab, "kvm")
            cmd[cmd.index("-smp")+1] = "4,sockets=1,cores=4,threads=1"
            cmd[cmd.index("-m")+1] = "1536M"
            ident=a.out.name+"-"+tag
            clock_option="" if arm in "09qrefghjk" else "clocksource=hpet "
            cmd += ["-kernel",str(a.kernel),"-initrd",str(image),"-append",
                    f"console=ttyS0 rdinit=/init panic=1 oops=panic {clock_option}loglevel=4 pc.id={ident} pc.arm={arm}" + (" pc.settle=1" if a.settle_clock else "") + (" pc.repeat=1" if a.repeat_policy else "")]
            serial=a.out/(tag+".serial")
            def host_snapshot(phase):
                folder = a.out / (tag + ".host-" + phase)
                folder.mkdir()
                for name in ("stat", "schedstat", "pressure/cpu"):
                    source = Path("/proc") / name
                    try:
                        data = source.read_bytes()
                    except FileNotFoundError:
                        (folder / (Path(name).name + ".unavailable")).write_text(str(source))
                    else:
                        (folder / Path(name).name).write_bytes(data)
            if a.host_accounting:
                host_snapshot("before")
            with serial.open("xb") as log:
                try:
                    rc=subprocess.run(["taskset","-c",a.cpus,*cmd],env=env,stdout=log,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,timeout=150).returncode
                except subprocess.TimeoutExpired:
                    rc="timeout"
            if a.host_accounting:
                host_snapshot("after")
            t=serial.read_text(errors="replace")
            state="disabled" if arm in "BXNO450eg" else "enabled"
            passed=(rc==0 and f"PC_DONE {ident} {arm} disabled" in t and
                    f"PC_BEFORE {state}" in t and f"PC_AFTER {state}" in t and
                    'PC_FAIL' not in t and 'Kernel panic' not in t and 'reboot: Power down' in t)
            (a.out/(tag+".json")).write_text(json.dumps(dict(rc=rc,sha=digest(serial),boot=passed,argv=cmd,qemu=version),indent=2))
            print(tag,passed,flush=True)
            failed |= not passed
    return int(failed)

if __name__ == "__main__":
    sys.exit(main())
