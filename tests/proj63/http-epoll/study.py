"""Run the predeclared Nginx pilot or holdout on isolated loopback."""
import argparse, gzip, hashlib, json, math, re, shutil, subprocess, sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"mutex-vm"))
from run import qemu_command,sha

def need(ok,what):
    if not ok: raise ValueError(what)

def boot_row(folder,plan):
    m=json.loads((folder/"boot.json").read_text())
    raw=folder/"serial.txt"; t=raw.read_text(errors="replace")
    arm=m["arm"];state="disabled" if arm in "AB" else "enabled"
    need(m["rc"]==0 and m["uart"]==sha(raw),"QEMU/serial")
    for marker in (f"HTTP_START id={m['id']} arm={arm} cpus=0-3",f"HTTP_DONE id={m['id']} arm={arm} state=disabled",
                   "HTTP_STATE before "+state,"HTTP_STATE after "+state,'using the "epoll" event method',"reboot: Power down"):
        need(marker in t,marker)
    need("HTTP_FAIL" not in t and "Kernel panic" not in t,"guest status")
    for name in ("/nginx","/client","/http.conf"):
        need(plan["files"][name]+"  "+name in t,name)
    filtered=plan.get("release_filter",False)
    if arm=="E" or (filtered and arm=="D"):
        need("MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1" in t and plan["files"]["/bin/scx_candidate"]+"  /bin/scx_candidate" in t,"candidate")
    if arm in "CD" and not filtered:need("a1dd7eef3c3ccd5ad53e22ca0a1892391dafca5cb961f6d98343f8b5fbf4c9af  /bin/scx_lockcoop" in t,"baseline")
    if arm in "CDE":
        health=re.findall(r"^diag fallback wait count=.*?map_fail=(\d+)$",t,re.M)
        need(health and all(value=="0" for value in health),"LockCoop map health")
    if arm in "DE":need(re.search(r"^MUTEX_PI_TOTAL [^\n]+ failed=0$",t,re.M),"PI map errors")
    if filtered and arm=="E":
        match=re.search(r"^MUTEX_RELEASE_FILTER trace=(\d+) empty=(\d+) owner_only=(\d+) full=(\d+) degraded=(\d+)$",t,re.M)
        need(match and int(match[5])==0 and int(match[1])==int(plan["diagnose"]),"filter toggle/health")
        if plan["diagnose"]: need(int(match[2])>0,"filter skipped work")
    elif filtered: need("MUTEX_RELEASE_FILTER" not in t,"control filter off")
    chunk=re.search(r"^HTTP_DATA\n([\s\S]*?)^HTTP_DATA_END$",t,re.M)
    need(chunk,"latency payload")
    latencies=gzip.decompress(bytes.fromhex(chunk.group(1)))
    need(hashlib.sha256(latencies).hexdigest()+"  /tmp/http-latencies" in t,"payload hash")
    samples=[tuple(map(int,r.split())) for r in latencies.splitlines()]
    need([(a,b) for a,b,v in samples]==[(a,b) for a in range(8) for b in range(2048)],"request accounting")
    quant=sorted(v for a,b,v in samples);n=len(quant)
    clients=re.findall(r"^HTTP_CLIENT tid=(\d+) completed=2048 err=0 wall_ns=(\d+)$",t,re.M)
    need([int(i) for i,v in clients]==list(range(8)),"client progress")
    timer=re.findall(r"^HTTP_TIME ns=(\d+) count=16384$",t,re.M);need(len(timer)==1,"time")
    cp=re.findall(r"^HTTP_CPU (before|after) cpu +([\d ]+)$",t,re.M)
    need([k for k,v in cp]==["before","after"],"CPU windows")
    def busy(field):
        vals=[int(i) for i in field.split()];return sum(vals[:8])-sum(vals[3:5])
    workers={ph:{int(pid):int(u)+int(s) for pid,u,s in re.findall(r"^HTTP_WORKER "+ph+r" (\d+) (\d+) (\d+)$",t,re.M)} for ph in ("before","after")}
    need(len(workers["before"])==2 and workers["before"].keys()==workers["after"].keys(),"same 2 nginx workers")
    cpu=sum(workers["after"].values())-sum(workers["before"].values())
    need(cpu>0 and busy(cp[1][1])>busy(cp[0][1]),"positive work")
    return dict(block=m["block"],arm=arm,rps=n*1e9/int(timer[0]),p99_ns=quant[math.ceil(.99*n)-1],
                p999_ns=quant[math.ceil(.999*n)-1],worst_client_ns=max(int(v) for i,v in clients),
                cpu_ticks_per_job=(busy(cp[1][1])-busy(cp[0][1]))/n,worker_ticks_per_job=cpu/n)

def study(a):
    out=a.out.resolve();out.mkdir()
    l=a.lab;d=a.inputs
    generator=a.db/"build-native/usr/gen_init_cpio"
    need(sha(a.base)=="d1e21a14194748a33b72da51dc02ba2376550b6176c633370463340503fea9f9","base")
    files={"/init":HERE/"init","/http.conf":HERE/"nginx.conf","/nginx":d/"pkg/usr/sbin/nginx","/client":d/"client",
           "/bin/scx_candidate":a.elf,**{"/http-libs/"+p.name:p for p in sorted((d/"libs").iterdir())}}
    need(files["/nginx"].is_file(),"nginx package")
    spec=out/"list"
    spec.write_text("dir /http-libs 0755 0 0\n"+"".join(f"file {k} {v.resolve()} 0755 0 0\n" for k,v in files.items()))
    image=out/"input.cpio"
    with image.open("xb") as f,a.base.open("rb") as src:
        shutil.copyfileobj(src,f);subprocess.run([str(generator),"-t","0",str(spec)],check=True,stdout=f)
    kernels={k:a.kernel if k=="E" else a.db/("build-native" if k in "AC" else "build-mutex-only")/"arch/x86/boot/bzImage" for k in "ABCDE"}
    if a.baseline_pi_kernel:
        for arm in "BD": kernels[arm]=a.baseline_pi_kernel
    if a.release_filter: kernels={k:a.kernel for k in "ABCDE"}
    order=["DE"] if a.pilot else ["BDE","EDB","DEB","BED","DBE","EBD","BDE","EDB"]
    plan=dict(order=order,cpus=a.cpus,cpio=sha(image),files={k:sha(v) for k,v in files.items()},kernels={k:sha(v) for k,v in kernels.items()})
    plan.update(release_filter=a.release_filter, diagnose=a.diagnose)
    (out/"plan.json").write_text(json.dumps(plan,indent=2)+"\n")
    rows=[];errors=[]
    for block,group in enumerate(order,1):
        for pos,arm in enumerate(group,1):
            tag=f"{block:02}-{pos:02}-{arm}";folder=out/tag;folder.mkdir()
            cmd,env,version=qemu_command(l,"kvm");cmd[cmd.index("-m")+1]="1536M";cmd[cmd.index("-smp")+1]="4,sockets=1,cores=4,threads=1"
            ident=out.name+"-"+tag
            cmd+=["-kernel",str(kernels[arm]),"-initrd",str(image),"-append",f"console=ttyS0,115200 rdinit=/init panic=1 oops=panic nokaslr clocksource=hpet loglevel=6 http.id={ident} http.arm={arm} http.filter={int(a.release_filter)} http.diagnose={int(a.diagnose)}"]
            with (folder/"serial.txt").open("xb") as f:
                try:rc=subprocess.run(["taskset","-c",a.cpus,*cmd],env=env,stdin=subprocess.DEVNULL,stdout=f,stderr=subprocess.STDOUT,timeout=120).returncode
                except subprocess.TimeoutExpired:rc="timeout"
            m=dict(arm=arm,id=ident,block=block,argv=cmd,rc=rc,uart=sha(folder/"serial.txt"),qemu=version)
            (folder/"boot.json").write_text(json.dumps(m,indent=2)+"\n")
            try:r=boot_row(folder,plan);rows.append(r);print(tag,r,flush=True)
            except (OSError,ValueError) as exc:errors.append([tag,str(exc)]);print(tag,"REJECT",exc,flush=True)
    (out/"rows.json").write_text(json.dumps(rows,indent=2)+"\n")
    (out/"failures.json").write_text(json.dumps(errors,indent=2)+"\n")
    if errors:raise SystemExit(1)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for opt in ("base","kernel","elf","inputs","db","lab","out"):p.add_argument("--"+opt,type=Path,required=True)
    p.add_argument("--release-filter",action="store_true");p.add_argument("--diagnose",action="store_true")
    p.add_argument("--baseline-pi-kernel",type=Path);p.add_argument("--pilot",action="store_true");p.add_argument("--cpus",default="0,2,4,6")
    study(p.parse_args())
