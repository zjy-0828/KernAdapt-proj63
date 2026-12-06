"""Recreate a route initramfs from the archived Linux tools and an unchanged PID1."""
import argparse
import subprocess
from pathlib import Path
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("--inputs",type=Path,required=True,help="extracted inputs.tar.gz")
p.add_argument("--packer",type=Path,required=True,help="Linux x86_64 gen_init_cpio")
p.add_argument("--init",type=Path,required=True)
p.add_argument("--out",type=Path,required=True)
p.add_argument("--observer",action="store_true")
p.add_argument("--rebuilt",type=Path,help="optional directory with newly compiled edge_loader/edge.bpf.o")
a=p.parse_args();a.out.parent.mkdir(parents=True,exist_ok=True)
if a.out.exists():p.error("choose a new output path")
d=a.inputs.resolve()
lines=[f"dir /{n} {mode} 0 0" for n,mode in [("bin","0755"),("lib","0755"),("lib64","0755"),("lib/x86_64-linux-gnu","0755"),("dev","0755"),("proc","0755"),("sys","0755"),("tmp","01777"),("run","0755")]]
lines+=["nod /dev/console 0600 0 0 c 5 1","nod /dev/null 0666 0 0 c 1 3","nod /dev/urandom 0444 0 0 c 1 9"]
entries=[("/init",a.init.resolve(),"0755"),("/bin/busybox",d/"bin/busybox","0755"),("/bin/scx_lockcoop",d/"bin/scx_lockcoop","0755"),("/bin/owner_progress_bench",d/"bin/owner_progress_bench","0755"),("/bin/route_enroll",d/"bin/route_enroll","0755"),("/lib64/ld-linux-x86-64.so.2",d/"lib/ld-linux-x86-64.so.2","0755")]
entries += [("/lib/x86_64-linux-gnu/"+n,d/"lib"/n,"0755" if n=="libc.so.6" else "0644") for n in ("libc.so.6","libelf.so.1","libz.so.1")]
if a.observer:
    loader=(a.rebuilt/"edge_loader").resolve() if a.rebuilt else d/"bin/edge_loader"
    obj=(a.rebuilt/"edge.bpf.o").resolve() if a.rebuilt else d/"bpf/edge.bpf.o"
    entries+= [("/bin/edge_loader",loader,"0755"),("/bin/edge.bpf.o",obj,"0644")]
for name,src,mode in entries:
    if not src.is_file():p.error("missing source "+str(src))
    lines.append(f"file {name} {src} {mode} 0 0")
li=Path(str(a.out)+".list");li.write_text("\n".join(lines)+"\n")
with a.out.open("xb") as f:subprocess.run([str(a.packer.resolve()),"-t","0",str(li.resolve())],stdout=f,check=True)
