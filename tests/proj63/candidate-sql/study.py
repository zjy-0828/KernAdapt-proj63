"""Run a counterbalanced MariaDB study or verify all its cold boots offline."""
import argparse
import importlib.util
import json
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "route-db"
sys.path.insert(0, str(DB))
import run as guest
spec = importlib.util.spec_from_file_location("sql_evidence_audit", DB/"analyze.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)

BASE_SHA = "d1e21a14194748a33b72da51dc02ba2376550b6176c633370463340503fea9f9"
OPTIONS = {
    "candidate-default": "--mutex-pi",
    "candidate-nest": "--mutex-pi --nest-prefer-idle-prev",
    "candidate-slow": "--mutex-pi",
    "candidate-combined": "--mutex-pi --nest-prefer-idle-prev --pi-gate-urgent",
    "candidate-gate": "--mutex-pi --pi-gate-urgent",
}

def image(base, elf, generator, out):
    audit.need(guest.sha(base) == BASE_SHA, "frozen database seed")
    with tempfile.TemporaryDirectory() as tmp:
        spec = Path(tmp) / "files.list"
        spec.write_text(f"file /init {DB/'guest-init'} 0755 0 0\nfile /bin/scx_candidate {elf.resolve()} 0755 0 0\n")
        with out.open("xb") as stream, base.open("rb") as source:
            shutil.copyfileobj(source, stream)
            subprocess.run([str(generator), "-t", "0", str(spec)], stdout=stream, check=True)

def design(arms, rounds):
    # Rotate the starting arm. Reverse alternate full cycles to vary predecessors.
    return [list((arms if b // len(arms) % 2 == 0 else arms[::-1])[(i+b) % len(arms)]
                 for i in range(len(arms))) for b in range(rounds)]

def run(a):
    out = a.out.resolve()
    out.mkdir(exist_ok=False)
    initrd = out / "input.cpio"
    image(a.base, a.elf, a.generator, initrd)
    arms = a.arms
    audit.need(len(arms) == len(set(arms)) and a.rounds > 0, "distinct arms and positive block count")
    native, pi = (a.kernels / k / "arch/x86/boot/bzImage" for k in ("build-native","build-mutex-only"))
    images = {arm: native if arm in ("plain","coop") else a.candidate_kernel if arm in OPTIONS else pi for arm in arms}
    plan = dict(schema=2, accel=a.accel, rows=design(arms,a.rounds), cpus=a.cpus, base=BASE_SHA, cpio=guest.sha(initrd),
                candidate=guest.sha(a.elf), init=guest.sha(DB/"guest-init"),
                kernels={k:guest.sha(v) for k,v in images.items()})
    audit.need(all(plan["kernels"][arm]==audit.EXPECTED_KERNELS["native" if arm in ("plain","coop") else "pi"]
                   for arm in arms if arm not in OPTIONS), "baseline kernel identity")
    (out/"plan.json").write_text(json.dumps(plan,indent=2)+"\n")
    for block, row in enumerate(plan["rows"],1):
        for pos, arm in enumerate(row,1):
            tag = f"{block:02}-{pos:02}-{arm}"
            try:
                guest.trial(out,tag,arm,initrd,a.kernels,a.lab,a.cpus,kernel_override=images[arm],accel=a.accel)
            except RuntimeError as exc:
                print("Retained failed boot", exc, flush=True)

def replay(source, out):
    plan = json.loads((source/"plan.json").read_text())
    audit.need(plan["base"] == BASE_SHA and guest.sha(source/"input.cpio") == plan["cpio"], "common SQL initrd digest")
    for arm, digest in plan["kernels"].items():
        if arm not in OPTIONS:
            audit.need(digest == audit.EXPECTED_KERNELS["native" if arm in ("plain","coop") else "pi"], "frozen baseline image")
    expected = {f"{i:02}-{j:02}-{arm}" for i,group in enumerate(plan["rows"],1)
                for j,arm in enumerate(group,1)}
    directories = {entry.name for entry in source.iterdir() if entry.is_dir()}
    audit.need(not directories-expected, "unexpected boot directories")
    stop_file=source/"stopped.json"
    stopped=json.loads(stop_file.read_text()) if stop_file.exists() else None
    complete_before_stop=set(stopped["complete_at_stop"]) if stopped else set()
    audit.need(complete_before_stop <= expected, "cancellation refers to unscheduled boot")
    incomplete=[]
    rows, failures, serials = [], [], set()
    for block, group in enumerate(plan["rows"],1):
        for pos, arm in enumerate(group,1):
            tag = f"{block:02}-{pos:02}-{arm}"
            folder = source/tag
            if stopped and tag not in complete_before_stop and not (folder/"boot.json").exists():
                status = "interrupted, partial UART retained" if (folder/"serial.txt").exists() else "not started"
                incomplete.append({"boot":tag, "status":status})
                continue
            try:
                meta = json.loads((folder/"boot.json").read_text())
                audit.need(meta["arm"]==arm and meta["tag"]==tag and meta["id"]==f"{source.name}-{tag}"
                           and meta["hostcpus"]==plan["cpus"], "planned arm and guest identity")
                argv=meta["argv"]
                audit.need(argv[argv.index("-accel")+1] == plan.get("accel","tcg"), "actual accelerator")
                r, _, bins = audit.boot(folder,block,pos,image_identity=(plan["kernels"][arm],plan["cpio"]),
                                         candidate_opts=OPTIONS.get(arm))
                audit.need(r["serial_sha256"] not in serials, "repeated serial")
                serials.add(r["serial_sha256"])
                text = (folder/"serial.txt").read_text()
                if plan.get("schema",1) >= 2:
                    samples = re.findall(r"^P63DB_CPU phase=(begin|end) ((?:[a-z]+=[0-9]+ ?)+)$", text, re.M)
                    audit.need([x for x,_ in samples] == ["begin", "end"], "guest CPU window")
                    ctr = [dict((k,int(v)) for k,v in re.findall(r"([a-z]+)=([0-9]+)", fields)) for _,fields in samples]
                    delta = {k:v-ctr[0][k] for k,v in ctr[1].items()}
                    audit.need(len(delta)==8 and min(delta.values())>=0 and sum(delta.values())>0, "monotonic CPU counters")
                    r["guest_ticks"]=sum(delta.values())
                    r["guest_busy_pct"]=100*(1-(delta["idle"]+delta["iowait"])/r["guest_ticks"])
                r["urgent_denials"]=None
                r["pi_map_failures"]=None
                if arm == "both" or arm in OPTIONS:
                    r["pi_map_failures"]=int(audit.only(r"^MUTEX_PI_TOTAL [^\n]+ failed=(\d+)$",text))
                    audit.need(r["pi_map_failures"] == 0, "PI adapter reported failed map operations")
                if arm in OPTIONS:
                    slow = arm in ("candidate-slow","candidate-combined")
                    audit.need(text.count(f"P63DB_CANDIDATE sha256={plan['candidate']} slow={int(slow)}")==1,
                               "actual candidate binary and mode")
                    if arm in ("candidate-gate","candidate-combined"):
                        r["urgent_denials"]=int(audit.only(r"^MUTEX_PI_URGENT denied=(\d+)$",text))
                    if slow:
                        audit.need("MUTEX_ORDINARY_TARGET symbol=proj63_mutex_lock_slowpath slow_only=1" in text,
                                   "PI kernel slowpath attached")
                r["p999_bin_ms"]=audit.hist_quantile([(x["log_bin_center_ms"],x["events"]) for x in bins],r["commits"],.999)
                rows.append(r)
            except (OSError, ValueError, KeyError) as exc:
                failures.append({"boot":tag, "reason":str(exc)})
    out.mkdir(exist_ok=False)
    (out/"failures.json").write_text(json.dumps(failures,indent=2)+"\n")
    (out/"incomplete.json").write_text(json.dumps(incomplete,indent=2)+"\n")
    if rows:
        audit.table(out/"boots.csv",rows)
        for arm in plan["rows"][0]:
            sample = [row for row in rows if row["arm"]==arm]
            if sample:
                print(arm,len(sample),*(round(statistics.median(r[m] for r in sample),2) for m in ("tps","p99_ms","p999_bin_ms")))
    if failures:
        raise SystemExit(f"{len(failures)} invalid boots, see failures.json")
    if incomplete:
        print(f"{len(incomplete)} incomplete or unstarted boots, see incomplete.json")
        raise SystemExit(2)

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    subs=parser.add_subparsers(dest="command", required=True)
    runner=subs.add_parser("run")
    for name in ("out","base","elf","generator","kernels","candidate-kernel","lab"):
        runner.add_argument("--"+name,type=Path,required=True)
    runner.add_argument("--cpus",required=True)
    runner.add_argument("--accel",choices=("tcg","kvm"),default="tcg")
    runner.add_argument("--rounds",type=int,required=True)
    runner.add_argument("--arms",nargs="+",choices=("plain","coop","pi","both",*OPTIONS),required=True)
    checker=subs.add_parser("replay")
    checker.add_argument("source",type=Path)
    checker.add_argument("out",type=Path)
    args=parser.parse_args()
    if args.command=="run":
        run(args)
    else:
        replay(args.source,args.out)
