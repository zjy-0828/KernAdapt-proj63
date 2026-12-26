#!/usr/bin/env python3
"""Build three target kernels, or verify a triplet captured across real boots."""
import argparse
import csv
import gzip
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import struct
import subprocess
import sys

HERE = Path(__file__).resolve().parent
SUITE = HERE.parent / "auto-reader-vm"
ARMS = ("native", "off", "on")
MACRO = "PROJ63_RWSEM_READER_PI"
FIXTURE = "PROJ63_AUTO_READER_VM_TEST"
ARCH = {"x86_64": ("x86_64", "bzImage", "arch/x86/boot/bzImage"),
        "aarch64": ("arm64", "Image", "arch/arm64/boot/Image")}
HEADER = ("arm","release","arch","config_sha256","build_id","image_sha256")


def check(ok, detail):
    if not ok:
        raise ValueError(str(detail))


def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024*1024), b""):
            h.update(chunk)
    return h.hexdigest()


def enabled(config):
    return dict(re.findall(r"^CONFIG_(\w+)=(.*)$",config.read_text(),re.MULTILINE))


def read_id(notes):
    # x86_64 and little-endian arm64 both use little-endian ELF note headers.
    data = notes.read_bytes()
    ids = []
    pos = 0
    while pos + 12 <= len(data):
        namesz, descsz, kind = struct.unpack_from("<III", data, pos)
        pos += 12
        name = data[pos:pos+namesz].rstrip(b"\0")
        pos += (namesz+3) & ~3
        desc = data[pos:pos+descsz]
        pos += (descsz+3) & ~3
        check(pos <= len(data), "truncated runtime kernel note")
        if name == b"GNU" and kind == 3:
            ids.append(desc.hex())
    check(len(ids)==1, "runtime GNU build ID absent or ambiguous")
    return ids[0]


def build(args):
    lab = args.out.resolve()
    lab.mkdir(parents=True,exist_ok=False)
    base = args.base_config.resolve()
    archive = args.archive.resolve()
    arch, goal, image = ARCH[args.arch]
    common = ["EXPERT","SMP","PREEMPT","DEBUG_KERNEL","PROVE_LOCKING","DEBUG_ATOMIC_SLEEP",
              "DEBUG_RT_MUTEXES","DEBUG_RWSEMS","DETECT_HUNG_TASK","DETECT_HUNG_TASK_BLOCKER",
              "FUTEX","FUTEX_PI","SYSCTL","PROC_SYSCTL","PROC_FS","SYSFS","PRINTK","IKCONFIG","IKCONFIG_PROC",FIXTURE]
    # All three builds consume one frozen set of sources, even if the working tree changes.
    repo = HERE.parents[2]
    inputs = lab/"inputs"
    files = [SUITE/"prepare-source.sh", SUITE/"fixture.c", HERE/"edge.c",
             repo/"kernel/patches/proj63/ordinary-rwsem-pi.patch", repo/"kernel/patches/proj63/rwsem-reader-pi.patch"]
    if args.optimized:
        files.extend(repo/"kernel/patches/proj63"/name for name in ("rwsem-reader-fast.patch", "rwsem-writer-progress.patch"))
    with (lab/"inputs.sha256").open("x") as inventory:
        for source in files:
            dest = inputs/source.relative_to(repo)
            dest.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,dest)
            inventory.write(f"{sha(dest)}  {source.relative_to(repo)}\n")
    frozen_suite = inputs/SUITE.relative_to(repo)
    manifest = []
    check(args.jobs > 0, "jobs must be positive")
    for arm in ARMS:
        mode = "native" if arm=="native" else ("optimized" if args.optimized else "patched")
        tree = lab/("linux-"+mode)
        if not tree.exists():
            subprocess.run(["bash",frozen_suite/"prepare-source.sh",archive,tree,mode],check=True)
            shutil.copyfile(inputs/(HERE/"edge.c").relative_to(repo),tree/"kernel/locking/proj63_reader_edge.c")
            with (tree/"kernel/locking/Makefile").open("a") as makefile:
                makefile.write("obj-$(CONFIG_PROJ63_AUTO_READER_VM_TEST) += proj63_reader_edge.o\n")
        b = lab/("build-"+arm)
        b.mkdir()
        cfg = b/".config"
        if base.name.endswith(".gz"):
            with gzip.open(base,"rb") as src, cfg.open("wb") as dst:
                shutil.copyfileobj(src,dst)
        else:
            shutil.copyfile(base,cfg)
        opts = [tree/"scripts/config","--file",cfg]
        for key in (*common,"PROJ63_RWSEM_PI",MACRO):
            permit = ((key=="PROJ63_RWSEM_PI" and arm!="native") or
                      (key==MACRO and arm=="on") or key in common)
            opts.extend(["-e" if permit else "-d",key])
        for key in ("PREEMPT_RT","PREEMPT_DYNAMIC","SCHED_PROXY_EXEC","LOCALVERSION_AUTO"):
            opts.extend(["-d",key])
        if int(enabled(cfg).get("NR_CPUS","0")) < 4:
            opts.extend(["--set-val","NR_CPUS","4"])
        opts.extend(["--set-str","LOCALVERSION","-p63read-"+arm])
        subprocess.run(opts,check=True)
        env = {**os.environ,"ARCH":arch,"KBUILD_BUILD_USER":"proj63","KBUILD_BUILD_HOST":"target",
               "KBUILD_BUILD_VERSION":"1","KBUILD_BUILD_TIMESTAMP":"2025-12-01 00:00:00 UTC"}
        make = ["make","-s","--no-print-directory","-C",tree,f"O={b}"]
        with (b/"build.log").open("w") as log:
            subprocess.run([*make,"olddefconfig"],stdout=log,stderr=subprocess.STDOUT,env=env,check=True)
            conf = enabled(cfg)
            for key in common:
                check(conf.get(key)=="y",f"{arm}: missing CONFIG_{key} in resolved config")
            check((conf.get(MACRO)=="y")==(arm=="on"),"reader PI config")
            check((conf.get("PROJ63_RWSEM_PI")=="y")==(arm!="native"),"writer PI config")
            goals = [goal] + (["modules"] if conf.get("MODULES")=="y" else [])
            subprocess.run([*make,f"-j{args.jobs}",*goals],stdout=log,stderr=subprocess.STDOUT,env=env,check=True)
        release = subprocess.check_output([*make,"kernelrelease"],text=True,env=env).strip()
        notes = subprocess.check_output(["readelf","-n",b/"vmlinux"],text=True,env={**env,"LC_ALL":"C"})
        ids = re.findall(r"Build ID: ([0-9a-f]+)",notes)
        check(len(ids)==1, "vmlinux has no unique GNU build ID")
        manifest.append((arm,release,args.arch,sha(cfg),ids[0],sha(b/image)))
        print(f"{arm}: {release}, image {b/image}",flush=True)
    check_pair(lab/"build-off/.config",lab/"build-on/.config")
    with (lab/"manifest.tsv").open("x",newline="") as out:
        w = csv.writer(out,delimiter="\t",lineterminator="\n")
        w.writerow(HEADER)
        w.writerows(manifest)


def check_pair(off, on):
    configs = [enabled(path) for path in (off, on)]
    for cfg in configs:
        for key in (MACRO, "LOCALVERSION"):
            cfg.pop(key, None)
    check(configs[0] == configs[1], "unexpected effective Kconfig difference between off and on")


def verify_edges(log, arm):
    rows = [dict(term.split("=", 1) for term in line.split()) for line in
            re.findall(r"\bP63RE (case=[^\r\n]+)", log)]
    check([r["case"] for r in rows] == ["0","1","2","3"] and
          len(re.findall(r"\bP63RE done=4\b",log)) == 1, "incomplete edge suite")
    for i, r in enumerate(rows):
        expected = 19 if i in (1,2) and arm == "on" else 89
        check(int(r["waiting"]) == expected and r["restored"] == "89" and
              r["rc"] == "-4" and r["retry"] == "1" and
              min(int(r[k]) for k in ("reader","writer")) > 0 and
              r["reader"] != r["writer"], f"{arm} edge {i}: {r}")


def verify(args):
    root = args.runs
    with args.manifest.open() as f:
        manifest = list(csv.DictReader(f,delimiter="\t"))
    check([r["arm"] for r in manifest]==list(ARMS),"manifest needs exactly the three arms")
    seen = set()
    fixtures = []
    for item in manifest:
        arm = item["arm"]
        folder = root/arm
        def read(name):
            return (folder/name).read_text().strip()
        check(read("arm")==arm and read("arch")==item["arch"] and read("release")==item["release"],"boot identity")
        check(read("trigger")=="proj63.auto_readers=1","boot parameter")
        check(sha(folder/"kernel.config")==item["config_sha256"],"running configuration")
        conf = enabled(folder/"kernel.config")
        check(conf.get(FIXTURE)=="y" and (conf.get(MACRO)=="y")==(arm=="on") and
              (conf.get("PROJ63_RWSEM_PI")=="y")==(arm!="native"),"effective switches")
        check(read_id(folder/"kernel.notes")==item["build_id"],"running kernel build ID")
        bid = read("boot-id")
        check(re.fullmatch(r"[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}",bid) and
              bid not in seen,"malformed or reused boot ID")
        seen.add(bid)
        cpus = set()
        for part in read("online").split(","):
            bounds = [int(n) for n in part.split("-")]
            cpus.update(range(bounds[0],bounds[-1]+1))
        check(set(range(4))<=cpus,"CPUs 0 through 3 must be online")
        fixtures.append((arm,folder/"kernel.log",item["release"]))
    check_pair(root/"off/kernel.config",root/"on/kernel.config")
    for arm, path, release in fixtures:
        subprocess.run([sys.executable,SUITE/"judge.py",arm,path,"--release",release],check=True)
        if args.edges:
            verify_edges(path.read_text(errors="replace"), arm)
    print("Verified three separate boot identities, kernel build IDs, configurations and fixture results.")


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command",required=True)
    b = sub.add_parser("build")
    b.add_argument("--optimized",action="store_true",help="apply the reader fast path and reader admission progress patches")
    b.add_argument("--archive",required=True,type=Path)
    b.add_argument("--base-config",required=True,type=Path)
    b.add_argument("--out",required=True,type=Path)
    b.add_argument("--arch",choices=ARCH,default=platform.machine())
    b.add_argument("--jobs",type=int,default=8)
    v = sub.add_parser("verify")
    v.add_argument("--manifest",required=True,type=Path)
    v.add_argument("--runs",required=True,type=Path)
    v.add_argument("--edges",action="store_true",help="also verify the four static rwsem API cases")
    a = p.parse_args()
    if a.command=="build":
        build(a)
    else:
        verify(a)
