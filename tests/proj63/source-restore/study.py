"""Cold-boot the same verified source archive in five scheduler configurations."""
import argparse, importlib.util, json, math, os, re, statistics, subprocess
from pathlib import Path

HERE=Path(__file__).resolve().parent
import sys
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command, sha

BASE="d1e21a14194748a33b72da51dc02ba2376550b6176c633370463340503fea9f9"
KERNELS={"native":"705034521b6a2a2fb696918c1e02b3e3b55596aa55438e42935398e580948d32",
         "pi":"07f9a0fdbd2a53a941fe010839e76487558c76bafa5a8b385ea8f68c241a4d5e",
         "slow":"4f313cbb4d4985856af7de779047c0148ec9ee6457a7edd0b94847452a65f446"}

def require(ok,msg):
    if not ok:raise ValueError(msg)

def parsed(folder, plan):
    meta=json.loads((folder/"boot.json").read_text())
    arm=meta["arm"]; text=(folder/"serial.txt").read_bytes().decode(errors="replace").replace("\r","")
    state="disabled" if arm in "AB" else "enabled"
    require(meta["rc"]==0 and sha(folder/"serial.txt")==meta["uart"],"boot and serial")
    require(meta["kernel"]==plan["kernels"][arm] and meta["initrd"]==plan["cpio"],"input identity")
    for mark in (f"RESTORE_START id={meta['id']} arm={arm} cpu=0-3 clock=hpet",f"RESTORE_DONE id={meta['id']} arm={arm} state=disabled",
                 "RESTORE_WORK state="+state,"RESTORE_FILES jobs=33 per_job=705 state="+state,"reboot: Power down"):
        require(text.count(mark)==1,mark)
    require("RESTORE_FAIL" not in text and "Kernel panic" not in text,"guest failure")
    for path,digest in plan["guest"].items():
        if path in ("/bin/scx_candidate","/bin/scx_lockcoop") and path!=({"C":"/bin/scx_lockcoop","D":"/bin/scx_lockcoop","E":"/bin/scx_candidate"}.get(arm)):
            continue
        require(digest+"  "+path in text, "guest file "+path)
    if arm=="E":
        require("MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1" in text,"slow probe")
    if arm in "DE":
        require(re.search(r"MUTEX_PI_TOTAL [^\n]+ failed=0$",text,re.M),"PI adapter")
    samples=[[int(x) for x in row] for row in re.findall(r"^RESTORE job=(\d+) tar_ns=(\d+) total_ns=(\d+) cpu_us=(\d+) rss_kib=(\d+)$",text,re.M)]
    require([r[0] for r in samples]==list(range(33)) and all(0<r[1]<=r[2] and min(r[3:])>0 for r in samples),"all jobs")
    times=sorted(r[2] for r in samples[1:])
    return dict(arm=arm,block=meta["block"],mean_ns=statistics.mean(times),p95_ns=times[30],p99_ns=times[31],
                tar_ns=statistics.mean(r[1] for r in samples[1:]),cpu_us=statistics.mean(r[3] for r in samples[1:]),
                maxrss_kib=max(r[4] for r in samples[1:]))

def main(a):
    out=a.out.resolve();out.mkdir()
    db=a.db.resolve();lab=a.lab.resolve();inputs=a.inputs.resolve()
    keys={"A":"native","B":"pi","C":"native","D":"pi","E":"slow"}
    images={"native":db/"build-native/arch/x86/boot/bzImage","pi":db/"build-mutex-only/arch/x86/boot/bzImage","slow":a.kernel.resolve()}
    require(all(sha(v)==KERNELS[k] for k,v in images.items()),"predeclared kernels")
    base=lab/"phase4-sql.N1z0Nk/root.cpio"
    require(sha(base)==BASE,"shared base")
    files={"/init":HERE/"init","/bin/restore":inputs/"restore","/bin/scx_candidate":a.elf.resolve(),
           "/source.tar":inputs/"source.tar","/files.sha256":inputs/"files.sha256"}
    if a.diagnose:
        files["/bin/prog-stats"]=inputs/"prog-stats"
    spec=out/"cpio.list"; spec.write_text("".join(f"file {k} {v} 0755 0 0\n" for k,v in files.items()))
    image=out/"input.cpio"
    with image.open("xb") as target,base.open("rb") as f:
        import shutil
        shutil.copyfileobj(f,target)
        subprocess.run([str(db/"build-native/usr/gen_init_cpio"),"-t","0",str(spec)],stdout=target,check=True)
    groups=["DE"] if a.pilot else ["ACEDB","CBDAE","BEACD","EDCBA","DABEC","BDECA","EADBC","DCAEB"]
    plan=dict(groups=groups,cpus=a.cpus,cpio=sha(image),kernels={k:KERNELS[v] for k,v in keys.items()},
              guest={k:sha(v) for k,v in files.items() if k not in ("/init","/bin/prog-stats")})
    plan["guest"]["/bin/scx_lockcoop"]="a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af"
    (out/"plan.json").write_text(json.dumps(plan,indent=2)+"\n")
    rows=[];errors=[]
    for block,group in enumerate(groups,1):
        for pos,arm in enumerate(group,1):
            tag=f"{block:02}-{pos:02}-{arm}"; folder=out/tag;folder.mkdir()
            q,env,qversion=qemu_command(lab,"kvm")
            q[q.index("-smp")+1]="4,sockets=1,cores=4,threads=1";q[q.index("-m")+1]="1536M"
            ident=out.name+"-"+tag
            q+=["-kernel",str(images[keys[arm]]),"-initrd",str(image),"-append",f"console=ttyS0,115200 rdinit=/init loglevel=6 panic=1 oops=panic nokaslr clocksource=hpet restore.arm={arm} restore.id={ident}"]
            with (folder/"serial.txt").open("xb") as f:
                try:rc=subprocess.run(["taskset","-c",a.cpus,*q],env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=120).returncode
                except subprocess.TimeoutExpired:rc="timeout"
            meta=dict(arm=arm,block=block,id=ident,rc=rc,argv=q,qemu=qversion,initrd=plan["cpio"],kernel=plan["kernels"][arm],uart=sha(folder/"serial.txt"))
            (folder/"boot.json").write_text(json.dumps(meta,indent=2)+"\n")
            try:
                row=parsed(folder,plan);rows.append(row);print(tag,row,flush=True)
            except ValueError as exc:
                errors.append([tag,str(exc)]);print(tag,"REJECT",exc,flush=True)
    (out/"rows.json").write_text(json.dumps(rows,indent=2)+"\n")
    (out/"failures.json").write_text(json.dumps(errors,indent=2)+"\n")
    if errors:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for opt in ("inputs","kernel","elf","db","lab","out"):p.add_argument("--"+opt,type=Path,required=True)
    p.add_argument("--diagnose",action="store_true")
    p.add_argument("--cpus",default="0,2,4,6");p.add_argument("--pilot",action="store_true")
    main(p.parse_args())
