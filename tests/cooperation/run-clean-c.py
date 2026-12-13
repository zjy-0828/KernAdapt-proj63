"""Boot a clean-C workload or lifecycle guest and audit the serial."""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tarfile

here = pathlib.Path(__file__).resolve().parent
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("mode", choices=("lifecycle", "workload"))
p.add_argument("--kernel", type=pathlib.Path, required=True)
p.add_argument("--output", type=pathlib.Path, required=True, help="new directory")
p.add_argument("--qemu", default="qemu-system-x86_64")
p.add_argument("--bios")
p.add_argument("--qemu-data")
p.add_argument("--archive", type=pathlib.Path, default=here / "clean-c-guests.tar.xz")
a = p.parse_args()
def digest(data):
    return hashlib.sha256(data).hexdigest()
kernel_sha = digest(a.kernel.read_bytes())
workload = a.mode == "workload"
member = "workload.cpio" if workload else "guest.cpio"
expected = "522c9c0a11d541574b58b21412baf1b9fdf6a1a4c6c7437c4768d43f2ce3f6f9" if workload else "8dd46d97177d6d33638e01e386f23938a9d9c37053241f31384d6b4de646507a"
with tarfile.open(a.archive, "r:xz") as archive:
    entry = archive.getmember(member)
    if not entry.isfile() or entry.size > 12*1024*1024:
        sys.exit("Unexpected guest archive member")
    data = archive.extractfile(entry).read()
if digest(data) != expected:
    sys.exit("Guest digest mismatch")
a.output.mkdir(parents=True, exist_ok=False)
initrd = a.output / member
initrd.write_bytes(data)
serial = a.output / "serial.log"
cmd = [a.qemu]
if a.qemu_data:
    cmd += ["-L", a.qemu_data]
if a.bios:
    cmd += ["-bios", a.bios]
cmd += ["-machine", "pc", "-accel", "tcg,thread=single", "-cpu", "max",
        "-smp", "6,sockets=1,cores=6,threads=1", "-m", "1536M", "-nodefaults",
        "-no-user-config", "-nic", "none", "-display", "none", "-monitor", "none",
        "-serial", "stdio", "-no-reboot", "-kernel", str(a.kernel), "-initrd", str(initrd),
        "-append", "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic p63lc.id=clean-c-lockcoop-lifecycle-1212-01"]
with serial.open("wb") as f:
    rc = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, timeout=180).returncode
receipt = dict(kernel_sha256=kernel_sha, initrd_sha256=expected, qemu_rc=rc, argv=cmd,
               serial_sha256=digest(serial.read_bytes()))
(a.output / "host.json").write_text(json.dumps(receipt, indent=2)+"\n")
if rc:
    sys.exit(rc)
validator = ["validate-reader-workload.py"] if workload else ["validate-lifecycle.py", "--serial"]
validator[0] = str(here / validator[0])
result = subprocess.run([sys.executable, *validator, str(serial)], stdout=subprocess.PIPE)
(a.output / "audit.json").write_bytes(result.stdout)
sys.stdout.buffer.write(result.stdout)
sys.exit(result.returncode)
