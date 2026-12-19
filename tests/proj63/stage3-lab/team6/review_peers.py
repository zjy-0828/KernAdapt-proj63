#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Second read of team1/2/3 evidence, using no runner code. AI assisted."""
from collections import Counter, defaultdict
from pathlib import Path
import csv
import hashlib
import json
import math
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_joint import BAD, BIOS, BOOT, INITRD, PREFIX, QEMU, check_qmp, common, extract, need, read_boot, sha

ROOT = Path(sys.argv[1]).resolve()
ORIG = Path("/home/zhoujingyi/ka-stage3-1220")
MEDIA = "537e737b1f5c1876d3c385a5044228834c48f0debbb6674515e752ce8641573c"
IMAGES = dict(f01="3324e8bf79b99b1f6af8df76ec1f11c359309160db71992de374bca654c7ef39",
              c01="75b2453fe53dbb0e1fa326d1499edcb1e7ca0e06b88e912af056443bece69927",
              cancel01="36a5f0d818d8ddc35f36b40a4c47b0e6a3cb17e64de528c237e43bea5933f266",
              cancel02="b9e897a35e43472f096241c967325cfa22a023836cfc7991c47bb6e1453fb94c")
ARMS = ["reader", "spin", "native", "writer"]
SERIALS = {}
SPANS = []
CLOCK = {}


def read(p):
    return json.loads(p.read_text())


def parts(row):
    pairs = [field.split("=", 1) for field in row.split()]
    result = dict(pairs)
    need(len(pairs) == len(result), "duplicate field")
    return result


def get_rows(raw, label):
    return [parts(row) for row in re.findall(r"(?m)^\[\s*\d+\.\d+\] " + label + r" (.+)$", raw)]


def verify_build(name):
    p = ROOT / name
    need(sha(p / "bzImage") == IMAGES[name], "image " + name)
    for row in (p / "files.sha256").read_text().splitlines():
        h, file = row.split()
        n = Path(file)
        src = ROOT / n.relative_to(ORIG) if n.is_absolute() else p / n
        need(sha(src) == h, name + "/" + file)
    cfg = extract((p / "bzImage").read_bytes())[0]
    need(cfg == (p / ".config").read_bytes(), "embedded config " + name)
    lines = cfg.decode().splitlines()
    for key in "PREEMPT SMP DEBUG_RT_MUTEXES DEBUG_RWSEMS DEBUG_ATOMIC_SLEEP PROVE_LOCKING LOCKDEP".split():
        need(f"CONFIG_{key}=y" in lines, name + " " + key)
    need("CONFIG_PREEMPT_RT=y" not in lines, "non-RT")
    if name.startswith("u01-"):
        arm = name[4:]
        for key, enabled in dict(UDF_CRED_RWLOCK=arm != "native", RWLOCK_PI=arm != "spin",
                                 RWLOCK_READER_PI=arm in ("native", "reader"),
                                 RWSEM_PI=True, RWSEM_READER_PI=True).items():
            need((f"CONFIG_PROJ63_{key}=y" in lines) == enabled, (name, key))
        need("CONFIG_UDF_FS=y" in lines and "CONFIG_MULTIUSER=y" in lines, "UDF config")


def guest(file, image, n, params, disk=False):
    p = ROOT / file
    b = read_boot(p)
    r, i = b["result"], b["identity"]
    need(i["ok"] is False and r["ok"] is True and r["exit"] == 0 and
         r == {**i, "exit": 0, "ok": True, "end": r["end"]}, file + " result")
    need(r["qemu"] == QEMU and r["bios"] == BIOS and r["boot"] == BOOT and
         r["kernel"] == IMAGES[image] and n == r["cpus"], "image or CPU")
    cmd = r["cmd"]
    arg = lambda k: cmd[cmd.index(k) + 1]
    media = None
    init = Path("busy.cpio")
    if disk:
        init = Path(file).parents[1] / "init.cpio"
        media = str(ORIG / "results/stage3.udf")
        need(arg("-drive") == f"if=none,id=udfdisk,file={media},readonly=on,format=raw" and
             r["media"] == MEDIA, "media")
    else:
        need(r["initrd"] == INITRD, "busy initrd")
    need(arg("-machine") == "pc,accel=kvm" and arg("-smp") == str(n) and
         arg("-kernel") == str(ORIG / image / "bzImage") and arg("-append") == PREFIX + params and
         arg("-initrd") == str(ORIG / init) and sha(ROOT / init) == r["initrd"], "guest launch")
    span, _ = check_qmp(b["qmp"], n, i["start"], r["end"], b["before"], b["after"], media, strict_clock=False)
    raw = b["serial"]
    need(not BAD.search(raw) and raw.count("Linux version 6.18.0 ") == 1 and
         raw.count(f"Kernel command line: {PREFIX}{params}\n") == 1 and
         raw.count(f"smp: Brought up 1 node, {n} CPUs") == 1 and raw.count("KA_GUEST_DONE") == 1
         and re.search(r"(?m)^KA_GUEST_DONE\n(?:\[\s*\d+\.\d+\] input: ImExPS/2 Generic Explorer Mouse "
                       r"as /devices/platform/i8042/serio1/input/input3\n)?\Z", raw), file + " serial")
    last = int(float(re.findall(r"(?m)^\[\s*(\d+\.\d+)\]", raw)[-1]) * 10**9)
    if span < last:
        CLOCK[file] = dict(qmp_ns=span, wall_ns=r["end"]-r["start"], last_guest_printk_ns=last)
    h = sha(p / "serial.log")
    need(h not in SERIALS.values(), "duplicate serial")
    SERIALS[file] = h
    SPANS.append((r["start"], r["end"], file))
    return raw


def static_udf():
    audit = read(ROOT / "team1/audit.json")
    media = ROOT / "results/stage3.udf"
    need(sha(media) == audit["media"] == MEDIA, "medium hash")
    raw = media.read_bytes()
    targets = {f"{c}{i:04d}" for c in "fd" for i in range(1, 257)}
    icbs = {}
    for hit in re.finditer(b"\x01\x01", raw):
        at = hit.start()
        if at % 4 or raw[at+19:at+20] != b"\x06":
            continue
        pos = at + 38 + int.from_bytes(raw[at+36:at+38], "little")
        name = raw[pos+1:pos+6].decode("ascii", "ignore")
        if name in targets and raw[pos] == 8:
            need(name not in icbs and bool(raw[at+18] & 2) == (name[0] == "d"), "UDF FID")
            icbs[name] = int.from_bytes(raw[at+24:at+28], "little")
    need(set(icbs) == targets and len(set(icbs.values())) == 512, "UDF FIDs incomplete")
    tsv = ROOT / "repo/docs/proj63/stage3/callsites.tsv"
    rows = list(csv.DictReader(tsv.read_text().splitlines(), delimiter="\t"))
    need(len(rows) == audit["refs"] == 199, "callsite count")
    f = Path.home() / "ka-coop-1218/deployment-1/build/linux"
    for r in rows:
        actual = (f / r["file"]).read_text().splitlines()[int(r["line"])-1]
        need(" ".join(actual.split()) == r["source_normalized"], "callsite drift")
    need(sum(r["scope"] == "scan.refs" and r["object"] == "s_cred_lock" for r in rows) == 6, "UDF callsites")
    return dict(lines=len(rows), udf_refs=6, unique_icbs=len(icbs))


def udf_rows(raw, arm, boot):
    stats = get_rows(raw, "KA12_STAT")
    keys = ("k", "gate", "count", "g0", "g1", "outer")
    same = lambda s: tuple(s[k] for k in keys)
    need(len(stats) == 10 and [same(s) for s in stats] ==
         [same(stats[0])] * 8 + [same(stats[8])] * 2, "superblock identity")
    need([(int(s["reads"]), int(s["writes"])) for s in stats] ==
         [(1, 0), (3, 0), (7, 1), (8, 2), (12, 3), (14, 5), (16, 7), (512, 39), (1, 0), (3, 0)],
         "credential use counts")
    need(all(s["arm"] == arm and s["clean"] == "1" for s in stats), "UDF arm or cleanup")
    first = stats[0]
    obj = first["k"]
    need(first["outer"] != obj and int(obj, 16), "outer vs inner")
    need(get_rows(raw, "KA12_BOOT") == [dict(id=boot, dev="/dev/vda", ro="1")] and
         get_rows(raw, "KA_UDF_PASS") == [dict(id=boot, unmounts="2")], "UDF boot")
    need(get_rows(raw, "KA12_REJECT") == [dict(errno="22")], "bad credentials")
    a, b = ("111,222,644", "111,222,755"), ("333,444,640", "333,444,750")
    need([(int(r["i"]), r["f"], r["d"]) for r in get_rows(raw, "KA12_PAIR")] ==
         [(i, *pair) for i, pair in zip([1, 2, 3, 6, 7, 8, 1], [a, b, b, b, a, a, b])], "credentials")
    burst, = get_rows(raw, "KA12_BURST")
    counts = [list(map(int, burst[k].split(","))) for k in ("file", "dir")]
    need(burst["mounts"] == "32" and all(len(x) == 2 and sum(x) == 248 and min(x) >= 0
                                           for x in counts), "burst denominator")
    acts = {(int(r["m"]), int(r["r"])): r for r in get_rows(raw, "KA12_ACT")}
    users = {int(r["m"]): r["tids"].split(",") for r in get_rows(raw, "KA12_USER")}
    edges = get_rows(raw, "KA12_EDGE")
    need(len(acts) == 9 and len(get_rows(raw, "KA12_ACT")) == 9 and
         [(int(x["m"]), int(x["n"])) for x in edges] == [(1, 0), (2, 0), (2, 1), (3, 0), (4, 0)],
         "UDF actions and waits")
    for (m, role), act in acts.items():
        need(act["k"] == obj and act["tid"] == users[m][role] and
             int(act["base"]) == int(act["final"]) == [89, 79, 19][role] and
             act["blocked"] == "0" and int(act["cpu"]) == role + 1, "UDF task")
        ts = list(map(int, act["ts"].split(",")))
        need(len(ts) == 4 and ts == sorted(ts) and ts[0] > 0, "UDF time order")
        if role == 2:
            need(int(acts[m, 0]["ts"].split(",")[2]) <= ts[1] and
                 (m != 2 or int(acts[m, 1]["ts"].split(",")[2]) <= ts[1]),
                 "early UDF entry")
    for e in edges:
        m, j = int(e["m"]), int(e["n"])
        who = users[m]
        if m == 4:
            kind, target, prio, count = "umount", first["outer"], "19,-1,19", 2**30
        elif arm in ("spin", "native"):
            kind, target, prio = "qrw", obj, "89,79,19" if m == 2 else "89,-1,19"
            count = {1: 767, 2: 1280 - 512*j, 3: 511}[m]
        elif m != 2:
            kind, target, prio, count = "gate", first["gate"], "19,-1,19", 2**30
        elif arm == "writer":
            kind, target, prio, count = "count", obj, "89,79,19", 2 - j
        else:
            kind, target = "guard", first[f"g{j}"]
            prio, count = ["19,79,19", "89,19,19"][j], 2 - j
            need(first["g0"] != first["g1"] and int(e["slot"]) == j and
                 e["slots"].split(",") == [who[0] if not j else "0", who[1]], "reader slot")
        pi = kind in ("umount", "gate", "guard")
        need(e["k"] == obj and e["target"] == target and e["kind"] == kind and
             e["waiter"] == who[2] and e["p"] == prio and int(e["count"]) == count and
             e["owner"] == (who[j] if pi else "0") and e["top"] == (who[2] if pi else "0")
             and int(e["drop"]) == j, "UDF wait edge " + kind)
        time = int(e["ns"])
        h = list(map(int, acts[m, j]["ts"].split(",")))
        w = list(map(int, acts[m, 2]["ts"].split(",")))
        need(h[1] <= time <= h[2] and (m == 4 or w[0] <= time <= w[1]) and
             (m != 4 or time <= w[0]), "UDF wait timestamp")
    need(get_rows(raw, "KA12_END") == [dict(m=str(m), k=obj, inside="0", fault="0", clean="1")
                                       for m in range(1, 5)], "UDF cleanup")
    return counts


def review_udf():
    stat = static_udf()
    base = ROOT / "team1"
    images = read(base / "images.json")
    for arm in ARMS:
        image = "u01-" + arm
        IMAGES[image] = images[arm]["kernel"]
        verify_build(image)
        need(sha(ROOT / image / "System.map") == images[arm]["map"], image)
    for n in ["init", "udf-init.c", "udfguest.py", "udf-check.py"]:
        need(sha(base / "smoke03" / n) == sha(base / "paired03" / n), "batch " + n)
    totals = {arm: Counter() for arm in ARMS}
    for b, arms, size in [("smoke03", ARMS, 1), ("paired03", ["reader", "spin"], 19)]:
        meta = read(base / b / "batch.json")
        expected = [f"{a}-{meta['stamp']}-{i:03d}" for i in range(1, size+1) for a in arms]
        need(meta["complete"] and meta["passed"] == expected, "UDF membership")
        for name in expected:
            arm = name.split("-")[0]
            p = f"team1/{b}/{arm}/{name}"
            raw = guest(p, "u01-" + arm, 4, f"printk.devkmsg=on udf.ka_diag=1 ka_udf_id={name}", True)
            f, d = udf_rows(raw, arm, name)
            totals[arm].update(boots=1, A_files=f[0], B_files=f[1], A_dirs=d[0], B_dirs=d[1])
    failed, = (base / "smoke02").glob("reader/*/serial.log")
    need("ValueError: KA12_PAIR" in (ROOT / "logs/udf02.log").read_text() and
         (ROOT / "logs/udf02.rc").read_text().strip() == "1", "UDF failed boot")
    return dict(static=stat, results=totals, smoke02_rejected=sha(failed),
                smoke03_initrd=sha(base / "smoke03/init.cpio"),
                paired03_initrd=sha(base / "paired03/init.cpio"))


def review_late():
    report = read(ROOT / "team2/readers.json")
    for row in (ROOT / "team2/MANIFEST.sha256").read_text().splitlines():
        h, name = row.split()
        need(sha(ROOT / "team2" / name) == h, name)
    need(sha(ROOT / "results/model01.json") == sha(ROOT / "team2/model.replay.json") ==
         report["model_sha256"], "model replay hash")
    totals = {}
    for candidate, arm in enumerate(["f01", "c01"]):
        verify_build(arm)
        counts = Counter()
        for n in [4, 6]:
            p = f"{arm}/late-{n}"
            raw = guest(p, arm, n, "ka_late=1000")
            started, = get_rows(raw, "KA_LATE start")
            reader = int(started["reader"])
            need(int(started["writer"]) != reader and int(started["cpus"]) == n
                 and int(started["candidate"]) == candidate and started["sem"] != started["guard"],
                 "late start")
            traces = get_rows(raw, "KA_LATE trace")
            end = get_rows(raw, "KA_LATE END")
            by_site = re.findall(r"KA_LATE site=(\d+) n=1000 late=(\d+) anon=(\d+) pi=(\d+) restored=1000", raw)
            need(len(by_site) == len(traces) == 5 and end == [dict(candidate=str(candidate))], "sites")
            for j, (t, row) in enumerate(zip(traces, by_site), 1):
                anonymous = j == 1 or (candidate and j in (2, 3))
                missed = not candidate and j in (2, 3)
                inherited = j > 3
                need(t == dict(site=str(j), generation="1", count="1", owner=str(0 if anonymous else reader),
                               prio="19" if inherited else "120", base="120", writer_prio="19", entered="0"),
                     "late owner or priority")
                need(tuple(map(int, row)) == (j, missed*1000, anonymous*1000, inherited*1000), "late classification")
                counts.update(n=1000, restored=1000, late=1000*missed, anon=1000*anonymous, pi=1000*inherited)
            need(SERIALS[p] == report["boots"][p]["serial"], p)
        need(dict(counts) == report["totals"][arm], arm + " totals")
        totals[arm] = counts
    regression = guest("c01/regress", "c01", 6, "p63.guard=1 p63.chaincheck=1 p63.check=1")
    totals["separate_regression"] = common(re.findall(r"(?m)^\[\s*\d+\.\d+\] (P63.+)$", regression))
    return totals


def detail_summary(rows):
    lat = sorted(int(r["response"]) for r in rows if r["rc"] == "-4")
    return dict(total=len(rows), cancelled=len(lat), grants=len(rows)-len(lat),
                within100ms=sum(x <= 100_000_000 for x in lat),
                p99_ns=lat[math.ceil(len(lat)*99/100)-1], max_ns=lat[-1],
                multi=sum(int(r["multi"]) for r in rows), no_signal=sum(r["event"] == "none" for r in rows))


def detail(rows, smoke=False):
    ids = {}
    for j, row in enumerate(rows, 1):
        n = {k: int(v) for k, v in row.items() if k not in ("event", "group")}
        need(n["n"] == j and n["final"] == n["base"] == 89 and n["boost"] == 19 and
             n["clean"] == n["reacquire"] == 1 and n["rc"] in (0, -4) and
             0 < n["rd_unlock"] <= n["rd_out"], "detail state")
        event = row["event"]
        group = row["group"]
        if group == "ordered":
            repeat = 1 if smoke else 100
            sub, index = divmod(j-1, repeat)
            need((n["i"], n["run"], n["slot"], event, n["multi"]) ==
                 (index, sub//4, (sub//2)%2, ["signal", "grant"][sub%2], 0), "ordered case")
        else:
            sub, index = divmod(j-1 - (8 if smoke else 0), 3 if smoke else 50)
            need((n["i"], group, n["multi"], event) ==
                 (index, ["run", "sleep", "reuse"][sub], int(index % 2 == 0), "race" if index % 10 else "none")
                 and -8 <= n["skew_us"] <= 8, "random case")
            if group == "reuse":
                need(n["slot"] == 0, "reuse slot")
            else:
                need(n["run"] == int(group == "run"), "reader state")
        which = int(group == "reuse" and n["i"] % 2)
        need(ids.setdefault(which, n["rid"]) == n["rid"] and len(set(ids.values())) == len(ids),
             "reused actor")
        if event == "none":
            need(n["send"] == n["sent"] == n["rc"] == 0, "signal-free control")
        else:
            need(0 < n["send"] <= n["sent"], "signal delivery")
        if n["rc"]:
            need(n["send"] and n["order"] == n["wr_unlock"] == n["wr_out"] == 0 and
                 0 <= n["response"] == n["ret"]-n["send"] < 5*10**9, "cancelled")
        else:
            need(n["order"] == 1 and not n["response"] and
                 n["rd_unlock"] <= n["ret"] <= n["wr_unlock"] <= n["wr_out"], "entered")
        if event == "signal":
            need(n["rc"] == -4 and n["retained"] == 89 and n["ret"] <= n["rd_unlock"], "signal won")
        elif event == "grant":
            need(not n["rc"] and n["ret"] <= n["send"] <= n["wr_unlock"], "grant won")
        if n["multi"]:
            need(n["second"] == (1 if n["rc"] else 2) and n["rd_unlock"] <= n["next_ret"] <= n["next_out"],
                 "next writer")
        else:
            need(n["second"] == n["next_ret"] == n["next_out"] == 0, "no other writer")


def review_cancel():
    t3 = read(ROOT / "team3/audit.json")
    out = {}
    for name in ["cancel01", "cancel02"]:
        verify_build(name)
        raw = guest(f"{name}/smoke", name, 4, "ka_cancel=smoke")
        rows = get_rows(raw, "KA_CANCEL ROW")
        need(len(rows) == 17, "smoke rows")
        detail(rows, True)
        values = [int(r["response"]) for r in rows if r["run"] == "1" and r["event"] == "signal"]
        need(values == t3[name], "baseline vs candidate")
        out[name] = values
    need(sha(ROOT / "cancel02/rtmutex.c") == sha(ROOT / "joint03/rtmutex.c"), "rtmutex identity")
    details = []
    releases = defaultdict(list)
    cases = [("ordered", 4), ("race", 4)] + [(f"race-4-{j}", 4) for j in range(2, 21)]
    cases += [(f"release-{n}-{j}", n) for n in [2, 4, 6] for j in range(1, 21)]
    cases += [(f"progress-4-{j}", 4) for j in [*range(1, 20), 21]]
    for name, n in cases:
        mode = name.split("-")[0]
        p = "cancel02/" + name
        raw = guest(p, "cancel02", n, "ka_cancel=" + mode)
        begin, = get_rows(raw, "KA_CANCEL BEGIN")
        end, = get_rows(raw, "KA_CANCEL END")
        need(begin == dict(mode=mode, cpus=str(n), preempt="1", rt_debug="1", rwsem_debug="1",
                           alloc_debug="1"), "cancel config")
        if mode == "release":
            row, = get_rows(raw, "KA_CANCEL RELEASE")
            need(all(int(row[k]) == 10000 for k in ["n", "multi", "slow"]) and
                 row["deferred"] == "0" and row["balanced"] == "1" and
                 0 < int(row["p99_ns"]) <= int(row["max_ns"]), "release")
            releases[n].append((int(row["p99_ns"]), int(row["max_ns"])))
            count, cancelled = 10000, 5000
        elif mode == "progress":
            row, = get_rows(raw, "KA_CANCEL PROGRESS")
            need(row == dict(last="1000", count_cancel="1000", downgrade="1000", empty_try="3000",
                             clean="1"), "progress")
            count, cancelled = 3000, 1000
        else:
            rows = get_rows(raw, "KA_CANCEL ROW")
            count = 800 if mode == "ordered" else 150
            need(len(rows) == count, "detail row count")
            detail(rows)
            cancelled = sum(r["rc"] == "-4" for r in rows)
            details.extend(rows)
        need(end == dict(mode=mode, total=str(count), cancel=str(cancelled), within100ms=str(cancelled),
                         grants=str(count-cancelled), reacquire=str(count)), "cancel count")
    for key, receipt in t3["boots"].items():
        need(receipt["serial_sha256"] == SERIALS[key], key)
    stats = {k: detail_summary([r for r in details if r["group"] == k])
             for k in ["ordered", "run", "sleep", "reuse"]}
    release = {str(k): dict(boots=len(v), p99_ns_range=[min(a for a, _ in v), max(a for a, _ in v)],
                            max_ns=max(b for _, b in v)) for k, v in releases.items()}
    total = detail_summary(details)
    need(stats == t3["groups"] and total == t3["all_detail"] and release == t3["release"],
         "team3 totals")
    interrupted = ROOT / "cancel02/progress-4-20"
    need(not (interrupted / "result.json").exists() and "KA_CANCEL" not in
         (interrupted / "serial.log").read_text() and
         "terminating on signal 15" in (interrupted / "stderr.log").read_text(), "progress interruption")
    out.update(release=release, groups=stats, total=total,
               progress=dict(attempts=21, completed=20, interrupted="progress-4-20",
                             interrupted_serial=sha(interrupted / "serial.log"), replacement="progress-4-21",
                             last=20000, count_cancel=20000, downgrade=20000, empty_try=60000))
    return out


if __name__ == "__main__":
    report = dict(team1=review_udf(), team2=review_late(), team3=review_cancel())
    need(len(SERIALS) == len(set(t[0] for t in SPANS)) == 150, "completed boot count")
    report.update(verified_functional_boots=len(SERIALS), realtime_anomalies=CLOCK, serial_sha256=SERIALS)
    print(json.dumps(report, indent=2))
