"""Pack a common uncompressed cpio with the cleanly stopped InnoDB seed."""
from pathlib import Path
import hashlib, json, os, re, subprocess, sys

lab, kernel_lab, scheduler, output = map(Path,sys.argv[1:])
here=Path(__file__).resolve().parent
root=lab/"root"
files={}
dirs=set(["/bin","/dev","/proc","/sys","/tmp","/run","/dev/shm","/etc","/lib64"])
def put(dst, src, mode=0o644):
    src=Path(src).resolve(strict=True)
    if dst in files and files[dst][0]!=src:
        raise ValueError((dst,src,files[dst]))
    files[dst]=(src,mode)
def subtree(dst,src):
    for p in src.rglob("*"):
        key=dst+"/"+str(p.relative_to(src))
        if p.is_dir(): dirs.add(key)
        elif p.is_file(): put(key,p)
put("/init",here/"guest-init",0o755)
put("/workload.lua",here/"workload.lua")
put("/bin/busybox","/usr/bin/busybox",0o755)
bins={"/usr/sbin/mariadbd":root/"usr/sbin/mariadbd","/usr/bin/sysbench":root/"usr/bin/sysbench",
      "/usr/bin/mariadb":root/"usr/bin/mariadb","/bin/scx_lockcoop":scheduler}
env=dict(os.environ,LD_LIBRARY_PATH=str(root/"usr/lib/x86_64-linux-gnu"))
for dst,src in bins.items():
    put(dst,src,0o755)
    ldd=subprocess.check_output(["ldd",str(src)],env=env,text=True)
    assert "not found" not in ldd,ldd
    for line in ldd.splitlines():
        m=re.match(r"\s*(\S+) => (/\S+)",line)
        if m: put("/lib/x86_64-linux-gnu/"+m[1],m[2],0o755)
        elif "/ld-linux-" in line:
            loc=line.strip().split()[0]
            put(loc,loc,0o755)
subtree("/usr/share/mysql/english",root/"usr/share/mysql/english")
subtree("/usr/share/mysql/charsets",root/"usr/share/mysql/charsets")
subtree("/usr/share/sysbench",root/"usr/share/sysbench")
subtree("/db",lab/"seed")
for k,val in {"passwd":"root:x:0:0:root:/root:/bin/sh\n","group":"root:x:0:\n",
              "hosts":"127.0.0.1 localhost\n"}.items():
    p=lab/("guest-"+k);p.write_text(val);put("/etc/"+k,p)
for k in [*files,*dirs]:
    dirs.update(str(p) for p in Path(k).parents if str(p)!="/")
lines=[f"dir {p} {('1777' if p in ('/tmp','/dev/shm') else '0755')} 0 0" for p in sorted(dirs,key=lambda x:(x.count('/'),x))]
lines += [f"file {d} {p} {m:04o} 0 0" for d,(p,m) in sorted(files.items())]
lines += [f"nod /dev/{n} 0666 0 0 c {maj} {minor}" for n,maj,minor in (("console",5,1),("null",1,3),("zero",1,5),("random",1,8),("urandom",1,9))]
inputs=output.with_suffix(".inputs.json")
inputs.write_text(json.dumps({k:[str(p),hashlib.sha256(p.read_bytes()).hexdigest()] for k,(p,m) in sorted(files.items())},indent=1)+"\n")
lst=output.with_suffix(".list");lst.write_text("\n".join(lines)+"\n")
with output.open("xb") as f:
    subprocess.run([str(kernel_lab/"build-native/usr/gen_init_cpio"),"-t","0",str(lst)],stdout=f,check=True)
print(output,output.stat().st_size,hashlib.sha256(output.read_bytes()).hexdigest())
