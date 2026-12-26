"""Tie first-round cold-boot host records to serial and challenge in-window budgeting."""
from pathlib import Path
import hashlib, json, re, subprocess, sys, tempfile

root = Path(__file__).resolve().parents[2]
log = root / "evidence/log/cooperation"
tools = root / "tests/cooperation"
kernel = json.loads((root / "kernel/locking/rwlock/validated-build.json").read_text())["profiles"]["C"]["kernel_sha256"]

def audit(mode, path, should_fail=None):
    cmd=[sys.executable, "-B"]
    if mode == 'lifecycle':
        cmd += [str(tools/'validate-lifecycle.py'), '--serial']
    else:
        cmd += [str(tools/'validate-reader-workload.py')]
    r=subprocess.run(cmd+[str(path)], capture_output=True, text=True)
    result=json.loads(r.stdout)
    if should_fail:
        if not r.returncode or should_fail not in result.get("reason",""):
            raise ValueError(("did not detect",should_fail,result))
        print("rejected",should_fail)
    elif r.returncode:
        raise ValueError(result)
    return result

for mode in ['lifecycle','workload']:
    folder=log/'recheck'/mode
    host=json.loads((folder/'host.json').read_text())
    serial=folder/'serial.log'
    if (host["qemu_rc"]!=0 or host["kernel_sha256"]!=kernel or
        host["serial_sha256"]!=hashlib.sha256(serial.read_bytes()).hexdigest() or
        audit(mode,serial)!=json.loads((folder/"audit.json").read_text())):
        raise ValueError("host/serial mismatch: "+mode)
    print("matching host and guest",mode)
original=log/"current-c-workload.serial"
raw=original.read_bytes()
windows=audit("workload",original)["windows"]
slice_line,=[line for line in raw.splitlines() if line.startswith(b'RWSEM_PI ') and b' kind=8 ' in line]
def field(k):
    return re.search(rb'\b'+k+rb'=(\w+)',slice_line)[1].decode()
if int(field(b'after'))-int(field(b'before'))!=500000:
    raise ValueError('wrong positive control')
first,=[w for w in windows if w["owner"]==field(b'owner') and w["sem"]==field(b'sem') and w["guard"]==field(b'backend')]
if not int(field(b'ns')) < first["donate_ns"] < first["restore_ns"]:
    raise ValueError("slice must precede the donation")
print("positive control", first["owner"], field(b'ns'), first["donate_ns"], first["restore_ns"])
with tempfile.TemporaryDirectory() as tmp:
    bad=Path(tmp)/'mutation.serial'
    bad.write_bytes(raw.replace(slice_line,re.sub(rb'ns=\d+', b'ns='+str(first["donate_ns"]+1).encode(),slice_line,count=1)))
    audit("workload",bad,"extra slice during PI")
    bad.write_bytes(raw.replace(b"lost=0",b"lost=1"))
    audit("workload",bad,"lost")
