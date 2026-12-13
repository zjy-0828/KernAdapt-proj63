"""Run an independent cold boot. QEMU_ROOT can select an unpacked QEMU installation."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
from outer import append, verify_outer

p = argparse.ArgumentParser()
p.add_argument("arm", choices=list("ABC"))
p.add_argument("build", type=Path)
p.add_argument("initrd", type=Path)
p.add_argument("result", type=Path)
p.add_argument("--legacy", choices=["typed-action", "rwsem-fifo"])
a = p.parse_args()
if a.legacy:
    from legacy_outer import append, verify_outer
fixture = [a.legacy] if a.legacy else []
here = Path(__file__).resolve().parent
kernel = a.build / "arch/x86/boot/bzImage"
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
config = here.parents[1] / "kernel/locking/rwlock" / (a.arm + ".config")
if digest(config) != digest(a.build / ".config"):
    sys.exit("configuration mismatch")
a.result.mkdir(parents=True, exist_ok=False)
ident = "reader-" + uuid.uuid4().hex
env = os.environ.copy()
argv = ["qemu-system-x86_64"]
if "QEMU_ROOT" in env:
    root = Path(env["QEMU_ROOT"])
    lib = root / "lib/x86_64-linux-gnu"
    env.update(LD_LIBRARY_PATH=str(lib), QEMU_MODULE_DIR=str(lib / "qemu"))
    argv = [str(root / "bin/qemu-system-x86_64"), "-L", str(root / "share/qemu"),
            "-bios", str(root / "share/seabios/bios-256k.bin")]
if env.get("HOST_CPUS"):
    argv = ["taskset", "-c", env["HOST_CPUS"]] + argv
argv += ["-machine","pc","-accel","tcg","-cpu","max","-smp","6,sockets=1,cores=6,threads=1",
         "-m","1536M","-nodefaults","-no-user-config","-nic","none","-display","none",
         "-monitor","none","-serial","stdio","-no-reboot","-kernel",str(kernel),
         "-initrd",str(a.initrd),"-append",append(ident,a.arm,*fixture)]
log = a.result / "guest.serial"
record = dict(id=ident, arm=a.arm, argv=argv, kernel_sha256=digest(kernel),
              config_sha256=digest(config), initrd_sha256=digest(a.initrd), passed=False)
try:
    with log.open("xb") as f:
        proc = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, timeout=150)
    record["qemu_rc"] = proc.returncode
    proc.check_returncode()
    record["outer"] = verify_outer(log.read_bytes(), ident, a.arm, *fixture)
    parser = here / "audit_typed_reader.py"
    options = []
    if a.legacy:
        parser = here / "legacy/audit_legacy_regression_v2.py"
        options = ["--fixture", a.legacy]
    inner = subprocess.run([sys.executable, str(parser), *options, "--arm",a.arm,
                            "--serial",str(log)], capture_output=True)
    (a.result/"inner.stdout").write_bytes(inner.stdout)
    (a.result/"inner.stderr").write_bytes(inner.stderr)
    inner.check_returncode()
    verdict = json.loads(inner.stdout)
    if inner.stderr or verdict["fixture_witness_pass"] is not True or verdict["arm"] != a.arm or verdict["serial_sha256"] != digest(log):
        raise ValueError("fixture evidence mismatch")
    record.update(inner=verdict, passed=True)
finally:
    (a.result/"result.json").write_text(json.dumps(record,indent=2)+"\n")
