"""Run the cancellation fixture on a six-vCPU diagnostic kernel."""
import argparse
import hashlib
import json
import pathlib
import subprocess
import sys
import tarfile

here=pathlib.Path(__file__).resolve().parent
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("kernel", type=pathlib.Path)
parser.add_argument("output", type=pathlib.Path)
parser.add_argument("--case", type=int, choices=(1,2,3), default=1)
parser.add_argument("--guest-bundle", type=pathlib.Path, default=here/"clean-c-guests.tar.xz")
parser.add_argument("--qemu", default="qemu-system-x86_64")
parser.add_argument("--bios")
parser.add_argument("--qemu-data")
args=parser.parse_args()

def digest(data):
    return hashlib.sha256(data).hexdigest()

def member(name, data, mode, ino):
    names=name.encode()+b"\0"
    fields=(ino,mode,0,0,1,0,len(data),0,0,0,0,len(names),0)
    header=b"070701"+b"".join(f"{f:08x}".encode() for f in fields)+names
    return header+b"\0"*(-len(header)%4)+data+b"\0"*(-len(data)%4)

with tarfile.open(args.guest_bundle,"r:xz") as source:
    base=source.extractfile("workload.cpio").read()
if digest(base)!="522c9c0a11d541574b58b21412baf1b9fdf6a1a4c6c7437c4768d43f2ce3f6f9":
    sys.exit("guest identity mismatch")
init=(here/"cancel-workload-init").read_bytes()
trigger=b"'echo 1 > \"$1\"'"
if init.count(trigger)!=1:
    sys.exit("ambiguous trigger")
init=init.replace(trigger,f"'echo {args.case} > \"$1\"'".encode())
# The kernel unpacks concatenated uncompressed NEWC archives in order.
archive=base+member("init",init,0o100755,1)+member("TRAILER!!!",b"",0,2)
args.output.mkdir(parents=True,exist_ok=False)
cpio=args.output/"guest.cpio"
cpio.write_bytes(archive)
cmd=[args.qemu]
if args.qemu_data:
    cmd+=["-L",args.qemu_data]
if args.bios:
    cmd+=["-bios",args.bios]
cmd+=["-machine","pc","-accel","tcg,thread=single","-cpu","max","-smp","6,sockets=1,cores=6,threads=1","-m","1536M","-nodefaults","-no-user-config","-nic","none","-display","none","-monitor","none","-serial","stdio","-no-reboot","-kernel",str(args.kernel),"-initrd",str(cpio),"-append","console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic p63lc.id=clean-c-lockcoop-lifecycle-1212-01"]
serial=args.output/"serial.log"
with serial.open("wb") as stream:
    try:
        rc=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,timeout=150).returncode
    except subprocess.TimeoutExpired:
        rc=124
receipt=dict(kernel_sha256=digest(args.kernel.read_bytes()),guest_sha256=digest(archive),qemu_rc=rc,case=args.case,argv=cmd,serial_sha256=digest(serial.read_bytes()))
(args.output/"host.json").write_text(json.dumps(receipt,indent=2)+"\n")
if rc:
    sys.exit(rc)
validator = "validate-grant-online.py" if args.case == 3 else "validate-cancel-online.py"
subprocess.run([sys.executable, "-B", str(here / validator), str(serial)], check=True)
