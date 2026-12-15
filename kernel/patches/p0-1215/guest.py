"""One private 2 -> 4 -> 6 CPU functional sequence. No performance measurement."""
from pathlib import Path
import argparse, json, os, re, runpy, shutil, subprocess as sp, tempfile, uuid
D=Path(__file__).resolve().parent
lib=runpy.run_path(str(D/"rebuild.py"))
need,sha,check=(lib[k] for k in ("need","digest","check"))
CFG,GEN,BIN=(lib[k] for k in ("CFG","GEN","BIN"))
PLAIN=runpy.run_path(str(D/"plain_events.py"))
READER=runpy.run_path(str(D/"reader_events.py"))
MODES={"rwsem":(2,"multi",60,6),"rwlock":(4,"multi",60,3),"reader":(6,"single",90,2)}
CPIO={"rwsem":"27715248a6e3fd95cd7a302aa0f41480a5e09cff6af47df5cc8e00847a38f8db",
      "rwlock":"c8eb7279d017d19fafa188d36875a302c7209c6fed9024ccad74afe3e3179ca4",
      "reader":"9978afff6985f8ad225c2f2c5764ef010b0788856535f6bc0cd710729e885fef"}
QEMU="d3c1a558ad220e77a4412048c8d96b44f8c2b41c7ad2a4ecfe522a4b122fe067"
BIOS="fc6d2ea888862e6b26d53fb877ab712324726eb8f44eb6baf076c64a31f1c3fb"
ENV=" cpus=0-5 current=0 allowed=0 debug_locks=1 scx=disabled enable_seq=0 panic_on_oops=1"
FAULT=re.compile(r"\b(?:TIMEOUT|WARNING|Oops(?![=])|BUG(?=:)|KASAN|KCSAN|UBSAN|P63RUN_FAIL|P63_CLOUD_FAIL)\b|"
                 r"timed out|Kernel panic|kernel BUG at|soft lockup|hard lockup|Invalid wait context|"
                 r"turning off the locking correctness validator|possible circular locking|"
                 r"rcu:.*(?:stall|starved)|messages? (?:dropped|lost)|dropped messages?|Call Trace:",re.I)

def append(mode,token):
    return ("console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr proj63.audit="+token+
            ("" if mode=="reader" else " proj63."+mode+"=1"))

def argv(mode,token):
    n,thread,_,_=MODES[mode]
    return ["QEMU","-L","DATA","-bios","BIOS","-accel","tcg,thread="+thread,"-machine","pc","-cpu","max",
            "-smp",str(n),"-m","512","-nodefaults","-no-user-config","-nic","none","-display","none",
            "-monitor","none","-serial","stdio","-no-reboot","-uuid",token,"-kernel","KERNEL","-initrd","RAM",
            "-append",append(mode,token)]

def audit(mode,raw,token):
    n,_,_,count=MODES[mode]
    need(str(uuid.UUID(token))==token and uuid.UUID(token).version==4,"boot nonce")
    need(0<len(raw)<1024*1024,"serial size")
    text=raw.decode("utf-8")
    need(not FAULT.search(text),"guest health")
    lines=[re.sub(r"^\[\s*\d+\.\d+\]\s+","",s) for s in text.splitlines()]
    expected=["Command line: "+append(mode,token),"Kernel command line: "+append(mode,token),f"smp: Brought up 1 node, {n} CPUs"]
    if mode=="reader":
        expected.extend(["P63_CLOUD_ENV phase=before"+ENV,"P63RUN_TRIGGER_BEGIN selected_reader_C",
                         "P63RUN_TRIGGER_END selected_reader_C","P63_CLOUD_ENV phase=after"+ENV,
                         "P63_CLOUD_C_RC=0"])
        need(sum("P63_CLOUD_" in l or "P63RUN_" in l for l in lines)==5,"unknown wrapper")
        result=READER["audit"](raw,"C")
        need(result["fixture_witness_pass"] and not result["native_rwlock_hardirq_verified"],"reader evidence")
    else:
        # This is one global completion marker, not a search for a successful suffix.
        done="P63_OPT_PID=1 RC=0"
        need(text.count("P63_OPT_PID")==1 and lines.count(done)==1,"guest PID/RC marker")
        need(lines.count(expected[2])==1,"CPU readiness")
        online=[i for i,s in enumerate(lines) if s.startswith("smpboot: Total of ")]
        need(len(online)==1 and lines[online[0]].startswith(f"smpboot: Total of {n} processors activated ("),"CPU activation")
        start,warm,end=lines.index(expected[2]),online[0],lines.index(done)
        family="P63RW" if mode=="rwsem" else "P63TL"
        rows=[i for i,s in enumerate(lines) if "P63RW" in s or "P63TL" in s]
        need(rows and start<warm<rows[0]<=rows[-1]<end,"fixture outside CPU-to-completion window")
        need(all(lines[i].startswith(family) and lines[i].count("P63RW")+lines[i].count("P63TL")==1
                 for i in rows),"foreign, embedded or repeated marker")
        expected.append(done)
        result=PLAIN["audit"](mode,text,token)
    expected.append("reboot: Power down")
    need(lines[-1]==expected[-1] and len(result["cases"])==count,"termination or case count")
    for prefix in ("Command line:","Kernel command line:","smp: Brought up","reboot: Power down"):
        need(sum(s.startswith(prefix) for s in lines)==1,prefix)
    indices=[]
    for event in expected:
        need(lines.count(event)==1,"missing or duplicate event")
        indices.append(lines.index(event))
    need(indices==sorted(indices),"boot event order")
    return count

def inputs(w,image):
    check(D,"SHA256SUMS")
    obj=w/"obj"
    check(w/"linux-6.18","postimage.sha256")
    sums={name:sha(obj/name) for name in lib["FILESET"]}
    need(sums==json.loads((w/"artifacts.json").read_bytes()),"new build receipt")
    need(sums[BIN]==image and sums[".config"]==CFG and sums["usr/gen_init_cpio"]==GEN,"image or config or generator")
    lib["imageproof"]((obj/BIN).read_bytes())

def ramdisk(mode,gen,tmp):
    init=tmp/"init"
    cmd=["gcc","-static"]
    if mode!="reader": cmd+=["-Wall","-Wextra","-Werror"]
    cmd+=["-Os"]
    if mode=="rwlock": cmd+=["-DTEST_RWLOCK"]
    src=D/("reader" if mode=="reader" else "plain")/"init.c"
    sp.run([*cmd,src,"-o",init],check=True,timeout=20)
    spec=tmp/"list"
    spec.write_text(f"file /init {init} 0755 0 0\ndir /dev 0755 0 0\nnod /dev/console 0600 0 0 c 5 1\n"+
                    ("dir /proc 0555 0 0\n" if mode=="reader" else "")+"dir /sys 0555 0 0\n")
    blob=tmp/"init.cpio"
    with blob.open("xb") as fp:
        sp.run([gen,"-t","0",spec],stdout=fp,check=True,timeout=5)
    need(sha(blob)==CPIO[mode],"new initrd not equivalent: stop before this boot")
    return blob

def tools():
    exe=Path(shutil.which("qemu-system-x86_64") or "MISSING").resolve(strict=True)
    data=exe.parents[1]/"share/qemu"
    bios=data.parent/"seabios/bios-256k.bin"
    need(data.is_dir() and sha(exe)==QEMU and sha(bios)==BIOS,"QEMU/BIOS pins")
    need(sp.check_output([exe,"--version"],timeout=5).startswith(b"QEMU emulator version 10.0.13 "),"QEMU version")
    return {"QEMU":exe,"DATA":data,"BIOS":bios}

def receipt(mode,uid,image,rc,serial):
    return dict(mode=mode,command=argv(mode,uid),kernel=image,config=CFG,generator=GEN,qemu=QEMU,bios=BIOS,
                initrd=CPIO[mode],nonce=uid,exit=rc,serial=sha(serial))

def run(w,out,image,live):
    os.umask(0o077)
    inputs(w,image)
    if live:
        need(not os.path.lexists(out),"new guest output required")
        need(not any(ch.isspace() for ch in str(out)) and not out.is_relative_to(D),"clean sibling path")
        out.mkdir()
    seen=set()
    for mode,(n,_,timeout,_) in MODES.items():
        row=out/(mode+".json")
        serial=out/(mode+".serial")
        if live:
            inputs(w,image)
            program=tools()
            nonce=str(uuid.uuid4())
            need(nonce not in seen,"nonce reuse")
            with tempfile.TemporaryDirectory(dir=out) as t:
                ram=ramdisk(mode,w/"obj/usr/gen_init_cpio",Path(t))
                mapping={**program,"KERNEL":w/"obj"/BIN,"RAM":ram}
                actual=[mapping.get(x,x) for x in argv(mode,nonce)]
                with serial.open("xb") as fp:
                    rc=sp.run(["timeout","--kill-after=5s",str(timeout)+"s",*actual],
                              stdin=sp.DEVNULL,stdout=fp,stderr=sp.STDOUT).returncode
                row.write_text(json.dumps(receipt(mode,nonce,image,rc,serial),indent=2)+"\n")
                need(rc==0 and tools()==program and sha(ram)==CPIO[mode],"launch, shutdown or identity")
            inputs(w,image)
        facts=json.loads(row.read_bytes())
        uid=facts["nonce"]
        need(facts==receipt(mode,uid,image,0,serial) and uid not in seen,"identity or nonzero exit")
        seen.add(uid)
        count=audit(mode,serial.read_bytes(),uid)
        print("live" if live else "replay",mode,n,"vCPU PASS",count,"functional cases",flush=True)
    inputs(w,image)
    print("Only targeted guest functions; no timing or broad native rwlock conclusion.")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["live","replay"])
    p.add_argument("work",type=Path)
    p.add_argument("out",type=Path)
    p.add_argument("approved_new_bzImage_sha256")
    a=p.parse_args()
    os.environ.clear()
    os.environ.update(PATH=os.defpath,LC_ALL="C")
    run(a.work.resolve(),a.out.resolve(),a.approved_new_bzImage_sha256,a.action=="live")

