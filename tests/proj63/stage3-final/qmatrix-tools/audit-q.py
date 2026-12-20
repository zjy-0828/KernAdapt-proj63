#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only review of team4/matrix.sh output on the original lab host."""
import argparse
from itertools import product
import json
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("root", type=Path)
p.add_argument("--complete", action="store_true", help="exit nonzero for a partial planned matrix")
a = p.parse_args()
root = a.root.resolve()
area = root / "qjoint/team4"
source = root / "final-repo/tests/proj63/stage3"
sys.path.insert(0, str(source))
import configcheck as cc

DHS = ("11", "00", "01", "10")
PLAN = ("11111","01111","10000","11010","11100","11110","00000")
WW = ("11111","01111")
ALL = ["".join(map(str,(m,w,r,t,u))) for m,w,r,t,u in product((0,1),repeat=5)
       if r <= w and t <= w and u <= min(r,t)]
cc.need(set(PLAN) <= set(ALL) and len(ALL) == 12, "PI dependency model")

def load(path):
    return json.loads(path.read_text())


def checked(folder, file):
    items = cc.manifest(folder / file)
    for name, sha in items.items():
        cc.need(cc.sha(folder / name) == sha, (folder,file,name))
    return items


def pin_check(g):
    raw = [json.loads(line) for line in (g / "qmp.jsonl").read_text().splitlines()]
    seq = next(x["id"] for x in raw if x.get("execute") == "query-cpus-fast")
    threads = next(x["return"] for x in raw if "return" in x and x.get("id") == seq)
    pins = {str(x["thread-id"]):2*x["cpu-index"]+2 for x in threads}
    left = load(g / "schedstat.before.json")
    right = load(g / "schedstat.after.json")
    cc.need(len(set(left) - set(pins)) == 1 and set(pins) < set(left), "host monitor thread")
    pins[next(iter(set(left) - set(pins)))] = 0
    for snap in (left, right):
        cc.need(set(snap) == set(pins), "QMP thread IDs")
        for tid, cpu in pins.items():
            rec = snap[tid]
            cc.need(rec["cpu"] == cpu and rec["affinity"] == [cpu], (tid,cpu))
    rec = load(g / "result.json")
    cc.need(rec["end"] > rec["start"] > 0 and
            rec["cmd"].count("-nic") == 1 and rec["cmd"][rec["cmd"].index("-nic")+1] == "none",
            "guest clock or network")
    return (rec["boot"],rec["qemu"],rec["bios"])


def replay(r, b, mode):
    pi, dh = r.name.split("-")
    is_module = mode == "1"
    rd = r/"ww.cpio" if is_module else root/"busy.cpio"
    args = SimpleNamespace(pi=pi,dh=dh,kernel=None,functional=root/"qjoint/lab/functional.sha256",
                           negative=not is_module,initrd=rd)
    info = cc.config(b, args)
    g = r/("guest-" + mode)
    raw, initrd = cc.boot(g,info,args)
    cc.check_records(raw,info,is_module)
    if is_module:
        cc.module_check(info,initrd,r/"module/ka_ww.ko")
    else:
        files = cc.cpio_members(initrd)
        cc.need(files == {"init":(source/"init").read_bytes()}, "isolated negative init")
    logs = [r/"kernel.log",r/"module.log"]
    for path in logs:
        log = path.read_text(errors="replace")
        cc.need(log.strip() and not re.search(r"\b(?:warning|error|fatal error):|undefined reference|"
                                             r"modpost: .*undefined", log, re.I), f"check build log {path}")
    info["build_logs"] = [str(x) for x in logs]
    info["rejected"] = cc.mutations(raw,info,is_module)
    cc.need(info == load(r/f"checked-{mode}.json"), "replay mismatch")
    info["platform"] = pin_check(g)
    if is_module:
        info["ww_native_retries"] = int(re.search(r"KA_CONFIG WW kind=wound .* retry=(\d+)",raw)[1])
        info["tagged"] = 100 * sum(int(v,16) != 0 for v in re.findall(
            r"KA_CONFIG WAIT .*? observed=([0-9a-f]+) ",raw))
        cc.need(info["tagged"] == 1000*int(dh[1]), "hung blocker sum")
        cc.need(info["blocks"] == 600 and info["cancels"] == 900, "entry totals")
    return info


def validate(r):
    b = Path((r/"build.path").read_text().strip())
    cc.need(b == r/"build", "build source")
    arm = checked(r,"arm.sha256")
    files = checked(r,"results.sha256")
    cc.need(set(arm) == set("build.path obj.path kernel.log module.log module/ka_ww.c module/Makefile "
                            "module/init module/ka_ww.ko ww.cpio modinfo imports".split()), "arm inventory")
    wanted = {str(f.relative_to(r)) for pat in ("guest-*/*","checked-*.json") for f in r.glob(pat)}
    cc.need(set(files) == wanted, "guest inventory")
    for name in ("ka_ww.c","Makefile","init"):
        cc.need((r/"module"/name).read_bytes() == (source/"wwmodule"/name).read_bytes(),name)
    cc.need("Kernel: arch/x86/boot/bzImage is ready" in (r/"kernel.log").read_text(), "link")
    log = (r/"module.log").read_text()
    for action,target in (("CC","ka_ww.o"),("LD","ka_ww.ko")):
        cc.need(re.search(r"\b"+action+r"\s+\[M\]\s+(?:\S*/)?"+re.escape(target)+r"$",log,re.M), target)
    cc.need(re.search(r"^vermagic:\s+6\.18\.0 SMP preempt mod_unload\s*$",(r/"modinfo").read_text(),re.M),
            "module ABI")
    nm = subprocess.check_output(["nm","-u",str(r/"module/ka_ww.ko")])
    cc.need(nm == (r/"imports").read_bytes(),"nm inputs")
    exported = {x.split()[1] for x in (b/"Module.symvers").read_text().splitlines()
                if x and x.split()[2] == "vmlinux"}
    imported = {x.split()[1] for x in nm.decode().splitlines() if x.split()[0] == "U"}
    cc.need(imported <= exported, f"module unresolved {imported-exported}")
    info = replay(r,b,"1")
    syms = (b/"System.map").read_text()
    typed = re.findall(r"^[a-f0-9]+ [Tt] (proj63_mutex_lock_slowpath(?:\.\S+)?)$", syms, re.M)
    cc.need(bool(typed) == (info["pi"][0] == "1" and info["dh"][0] == "0"),
            ("project slowpath",typed))
    info.update(project_slowpath=typed, batch=r.parent.name, checkout=(b/"checkout").read_text().strip(),
                build=str(b.relative_to(root)), arm_sha256=cc.sha(r/"arm.sha256"),
                results_sha256=cc.sha(r/"results.sha256"), imports=len(imported))
    if r.name == "11111-11":
        neg = replay(r,b,"negative")
        cc.need(neg["platform"] == info["platform"] and neg["kernel"] == info["kernel"]
                and neg["start"] != info["start"] and neg["initrd"] != info["initrd"], "isolation")
        info["isolation"] = {key:neg[key] for key in ("start","serial","initrd","rejected","guest")}
    return info

def inventory():
    good, failed, active, invalid = {}, [], [], []
    sources, boots, previous = set(), set(), []
    for r in sorted(area.glob("*/[01][01][01][01][01]-[01][01]")):
        trace = str(r.relative_to(root))
        if not (r/"passed").exists():
            item = dict(path=trace)
            for log in sorted(r.glob("guest-*/serial.log")) + [r/"kernel.log",r/"module.log"]:
                if not log.exists():
                    continue
                bad = next((line for line in log.read_text(errors="replace").splitlines() if re.search(
                    r"BUG:|WARNING:|Oops:|Kernel panic|KA_CONFIG FAIL|KA_WW FAIL|\berror:|\bwarning:|undefined reference",
                    line)),None)
                if bad:
                    item.update(first_diagnostic=bad, file=str(log.relative_to(root)), digest=cc.sha(log))
                    break
            if (r.parent/"rc").exists():
                item["job_rc"] = int((r.parent/"rc").read_text())
                failed.append(item)
            else:
                active.append(item)
            continue
        try:
            inputs = cc.manifest(r.parent/"inputs.sha256")
            fixture = cc.sha(source/"configtest.c")
            if inputs.get(str(source/"configtest.c")) != fixture:
                previous.append(trace)
                continue
            for key in ("guest.py","configtest.c","configcheck.py","debug.config",
                        "wwmodule/ka_ww.c","wwmodule/Makefile","wwmodule/init"):
                cc.need(cc.sha(source/key) == inputs[str(source/key)], f"stale input {key}")
            for name,h in inputs.items():
                cc.need(cc.sha(Path(name))==h, name)
            for line in (Path(__file__).parent/"q.sha256").read_text().splitlines():
                h,name=line.split()
                cc.need(cc.sha(r/"build"/Path(name).name)==h,name)
            info = validate(r)
            for boot in [info] + ([info["isolation"]] if "isolation" in info else []):
                cc.need(boot["start"] not in boots, "duplicate guest start")
                boots.add(boot["start"])
            sources.add(info["fixture"])
            good.setdefault(r.name,[]).append(info)
        except (AssertionError,ValueError,KeyError,IndexError,RuntimeError,TypeError,OSError,
                subprocess.CalledProcessError) as err:
            invalid.append(dict(path=trace,why=str(err)))
    return good, failed, active, invalid, previous


good,failed,active,invalid,previous = inventory()
selected = {k:max(v,key=lambda x:x["start"]) for k,v in good.items()}
pairs = {}
for dh in DHS:
    names = [pi + "-" + dh for pi in WW]
    if all(k in selected for k in names):
        x,y = [selected[k] for k in names]
        def keys(entry):
            return [line for line in (root/entry["build"]/".config").read_text().splitlines()
                    if not re.fullmatch(r"(?:CONFIG_PROJ63_MUTEX_PI=y|# CONFIG_PROJ63_MUTEX_PI is not set)",line)]
        pairs[dh] = dict(mutex_pi_only=keys(x)==keys(y), same_host=x["platform"]==y["platform"],
                         size_on_off={k:[x["abi"][k],y["abi"][k]] for k in ("mutex","ww","ctx","rwsem","typed")})
        if not pairs[dh]["mutex_pi_only"]:
            invalid.append(dict(path=names,why="paired effective .config differs outside mutex PI"))

planned = [pi+"-"+dh for dh in DHS for pi in ALL]
wanted = [pi+"-"+dh for dh in DHS for pi in WW]
missing = [x for x in planned if x not in selected]
used = [selected[k] for k in planned if k in selected]
summary = dict(planned=len(planned), covered=len(used), missing=missing, ww_covered=sum(k in selected for k in wanted),
               ww_missing=[k for k in wanted if k not in selected],
               negative_boot=any("isolation" in x for x in used),
               reader_debug=[x["pi"]+"-"+x["dh"] for x in used if x.get("debug_pairs")],
               extra_beyond_initial=[pi for pi in ALL if pi not in PLAN],
               blocks=sum(x["blocks"] for x in used), cancels=sum(x["cancels"] for x in used),
               held_typed_waits=200*len(used), ww_wound_rounds=1000*len(used), ww_die_rounds=1000*len(used),
               positive_mutations=sum(len(x["rejected"]) for x in used),
               tagged_wait_samples=sum(x["tagged"] for x in used), ww_pairs=pairs,
               completed=not missing and not invalid, failed_or_unfinished=failed,
               invalid_replays=invalid, active=active, older_fixture_passes_excluded=previous)
print(json.dumps(dict(summary=summary,runs=good),sort_keys=True,indent=2))
if invalid or (a.complete and missing):
    raise SystemExit(1)
