"""Replay the public-mutex functional experiments from their unedited serial streams."""
import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def fields(line):
    return dict(word.split("=", 1) for word in line.split() if "=" in word)


def numeric(line):
    return {k: int(v, 16 if k in {"lock", "backend"} else 10) for k, v in fields(line).items()}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def one(values, reason):
    check(len(values) == 1, f"{reason} ({len(values)} matches)")
    return values[0]


def loader_text(raw):
    text = raw.read_text(errors="strict")
    if "STAGE4_LOADER_" in text:
        # The isolated ready-control guest uses the same hash-checked UART
        # transport as the typed-rwlock guest. Preserve unrelated printk.
        from runpy import run_path
        decoder = run_path(str(Path(__file__).resolve().parents[1] / "route-stage4" / "audit.py"))
        return decoder["unpack_loader"](text)
    return text


def inspect(boot, arm, mode, identity):
    raw = boot / "serial.txt"
    meta = json.loads((boot / "boot.json").read_text())
    check(meta["exit"] == 0 and meta["serial_sha"] == digest(raw) and meta["mode"] == mode, "exit, serial or mode")
    check(meta["kernel_sha"] == identity["images"][arm], "kernel identity")
    check(meta["command"][-1].endswith("proj63.integration=" + mode), "guest setting")
    text = loader_text(raw)
    lines = text.splitlines()
    require = ["STAGE1_AFTER state=enabled ops=lockcoop", "STAGE1_EXIT rc=0 state=disabled",
               "P63ROUTE_DONE trials=8", "P63ACTION_DONE trials=4", "STAGE1_POWEROFF", "reboot: Power down"]
    for marker in require:
        check(text.count(marker) == 1, marker)
    opt = {"off": "", "on": "--mutex-pi", "trace": "--mutex-pi-trace"}[mode]
    check(re.search(r"STAGE1_ATTACH pid=\d+ opt=" + opt + r" state=enabled ops=lockcoop$", text, re.M), "attach")
    check(not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at |Failed to attach", text), "kernel or loader failure")
    expect_pi = int(arm != "native")
    trials = [numeric(s) for s in lines if "P63ROUTE trial=" in s]
    loads = [numeric(s) for s in lines if "P63ACTION trial=" in s]
    workers = [numeric(s) for s in lines if "P63WAITER trial=" in s]
    check([x["trial"] for x in trials] == list(range(8)), "FIFO fixture rounds")
    check([x["trial"] for x in loads] == list(range(4)) and len(workers) == 24, "ordinary fixture rounds")
    for v in trials:
        check(v["pi"] == expect_pi and v["base"] == v["before"] == v["after"] == 120 and
              v["waiting"] == (19 if expect_pi else 120) and v["class_before"] == v["class_after"] == 2
              and v["class_wait"] == (3 if expect_pi else 2), "FIFO snapshot")
    for v in loads:
        check(v["pi"] == expect_pi and v["class"] == v["end_class"] == 2 and v["prio"] == v["end_prio"] == 120
              and v["held"] < v["work_end"] <= v["released"] and v["max_sleep_oncpu"] >= 1, "ordinary fixture snapshot")
        ww = [w for w in workers if w["trial"] == v["trial"]]
        check([w["slot"] for w in ww] == list(range(6)) and len({w["tid"] for w in ww}) == 6, "workers")
        for w in ww:
            check(w["class"] == 2 and w["prio"] == 120 and
                  v["held"] <= w["req"] <= v["work_end"] <= w["acq"] <= w["rel"] and
                  (w["first_sleep"] == 0 or w["req"] <= w["first_sleep"] <= v["work_end"]), "sleep witness")
        check(sum(w["first_sleep"] != 0 for w in ww) >= v["max_sleep_oncpu"], "independent sample count")
    totals = [numeric(s) for s in lines if s.startswith("MUTEX_PI_TOTAL ")]
    check(len(totals) == int(mode != "off"), "status presence")
    if totals:
        check(totals[0]["failed"] == 0 and totals[0]["donated"] >= 8 * expect_pi and
              totals[0]["restored"] >= 8 * expect_pi, "map status")
    raw_events = [s for s in lines if s.startswith("MUTEX_PI ")]
    base = dict(boot=boot.name, arm=arm, mode=mode)
    summary = dict(**base, trials=8, ordinary_trials=4, waiters=24,
                   registrations=totals[0]["donated"] if totals else None,
                   restorations=totals[0]["restored"] if totals else None)
    def join_interruptible(events):
        if 'interruptible' not in identity:
            return
        from interruptible import inspect_chain
        stats = [fields(line) for line in lines if line.startswith("MUTEX_INTERRUPTIBLE ")]
        fixed = identity['interruptible'] in ('fixed','final','tracing')
        check(len(stats) == int(fixed and mode != 'off'), 'runtime collection switch')
        if identity['interruptible'] == 'tracing':
            links = [fields(line) for line in lines if line.startswith('MUTEX_INTERRUPT_LINK ')]
            check(len(links)==(0 if mode=='off' else 2),'exact tracing link count')
            if links:
                check({x['hook'] for x in links}=={'fentry','fexit'} and all(x['tracing']=='1' and int(x['prog'])>0 and int(x['btf'])>0 for x in links) and len({x['btf'] for x in links})==1 and len({x['id'] for x in links})==2, 'typed function link identity')
        if stats:
            if identity['interruptible'] in ('final','tracing'):
                check(stats[0].get('ambiguous') == '0', 'ambiguous public scope')
            check(int(stats[0]['cancelled']) >= 3 and int(stats[0]['cleaned']) >= 3, 'three public cancellations')
        retry = identity.get('retry') is True
        if retry and stats:
            check(int(stats[0]['cancelled']) >= 4 and int(stats[0]['cleaned']) >= 5 and
                  int(stats[0]['ok']) >= 1, 'retry public return counts')
        summary.update(inspect_chain(text,arm,mode,'fixed' if fixed else 'old',events,retry))

    if mode != "trace":
        join_interruptible([])
        check(not raw_events and "MUTEX_PI_PROG" not in text, "unexpected trace")
        return summary, [], [], []
    check(text.count("MUTEX_PI_STATUS lost=0 map_failed=0") == 1, "event loss")
    pattern = (r"MUTEX_PI ns=\d+ kind=\d+ site=\d+ lock=[0-9a-f]+ backend=[0-9a-f]+ "
               r"owner=\d+ waiter=\d+ donor=\d+ before=\d+ after=\d+ result=-?\d+")
    for line in raw_events:
        check(re.fullmatch(pattern, line), "incomplete raw event: " + line)
    events = [numeric(s) for s in raw_events]
    programs = [fields(s) for s in lines if s.startswith("MUTEX_PI_PROG ")]
    expected = {"lc_mutex_begin", "lc_mutex_end", "lc_mutex_priority", "lockcoop_enqueue",
                "lockcoop_dispatch", "lockcoop_running", "lockcoop_tick"}
    check(len(programs) == 7 and {p["name"] for p in programs} == expected and
          len({p["id"] for p in programs}) == 7 and len({(p["waits_id"], p["history_id"]) for p in programs}) == 1,
          "loaded programs/maps")
    for p in programs:
        check(p["uses_waits"] == "1" and p["uses_history"] == str(int(p["name"] not in {"lc_mutex_begin","lc_mutex_end"})),
              "map reference from " + p["name"])
    fifo, actions, checks = [], [], []
    common_lock = None
    for v in trials:
        low, high = v["low"], v["high"]
        matches = [e for e in events if e["owner"] == low and e["waiter"] == high]
        begin = one([e for e in matches if e["kind"] == 1 and v["ns_req"] <= e["ns"] <= v["ns_release"]], "public wait")
        key = begin["lock"]
        if common_lock is None:
            common_lock = key
        check(key == common_lock and begin["backend"] == key and begin["result"] == (8 if expect_pi else 32), "FIFO object/flags")
        group = [e for e in matches if e["lock"] == key and e["backend"] == begin["backend"]]
        end = one([e for e in group if e["kind"] == 4 and e["result"] == 0], "successful contention return")
        got = one([e for e in group if e["kind"] == 5 and e["result"] == high], "owner at public return")
        check(begin["ns"] <= end["ns"] <= got["ns"] <= v["ns_acquire"], "acquisition order")
        row = dict(**base, trial=v["trial"], lock=hex(key), owner=low, waiter=high, wait_ns=begin["ns"],
                   boost_ns=None, unlock_ns=None, restore_ns=None, end_ns=end["ns"], got_ns=got["ns"], donor=None,
                   restore_donor=None, actions_while_donated=None)
        if expect_pi:
            boost = one([e for e in group if e["kind"] == 2 and e["donor"] == high and e["before"] == 120 and e["after"] == 19], "direct donor")
            unlock = one([e for e in group if e["kind"] == 11], "owner entered public unlock")
            restore = one([e for e in group if e["kind"] == 3 and e["donor"] == 0 and e["before"] == 19 and e["after"] == 120], "restore")
            check(begin["ns"] <= boost["ns"] <= v["ns_release"] <= v["ns_unlock"] <= unlock["ns"] <= restore["ns"], "PI timeline")
            actions_during = sum(e["kind"] == 8 and e["owner"] == low and boost["ns"] <= e["ns"] <= restore["ns"] for e in events)
            check(actions_during == 0, "duplicate owner action while donated")
            row.update(boost_ns=boost["ns"], unlock_ns=unlock["ns"], restore_ns=restore["ns"], donor=high,
                       restore_donor=0, actions_while_donated=actions_during)
        else:
            check(not any(e["kind"] in (2,3) for e in group), "spurious native donation")
        row["slice_actions_before_unlock"] = sum(e["kind"] == 8 and e["owner"] == low and e["lock"] == key
            and begin["ns"] <= e["ns"] < v["ns_unlock"] for e in events)
        fifo.append(row)
    for v in loads:
        ww = [w for w in workers if w["trial"] == v["trial"]]
        check(v["lock"] != common_lock, "two distinct fixture mutexes")
        same = [e for e in events if e["lock"] == v["lock"] and e["owner"] == v["owner"]]
        begins = {}
        for w in ww:
            wait = one([e for e in same if e["kind"] == 1 and e["waiter"] == w["tid"] and
                        w["req"] <= e["ns"] <= v["work_end"]], "EXT waiter/owner")
            check(wait["backend"] == v["lock"] and wait["result"] == (8 if expect_pi else 32),
                  "EXT waiter backend/flags (verified images have zero offset)")
            edge = [e for e in same if e["waiter"] == w["tid"] and e["backend"] == v["lock"]]
            end = one([e for e in edge if e["kind"] == 4 and e["result"] == 0], "EXT contention completion")
            got = one([e for e in edge if e["kind"] == 5 and e["result"] == w["tid"]], "EXT actual new owner")
            check(wait["ns"] <= v["work_end"] <= end["ns"] <= got["ns"] <= w["acq"], "EXT return sequence")
            begins[w["tid"]] = wait["ns"]
        check(not any(e["kind"] == 2 for e in same), "RT donation to a normal owner in positive fixture")
        admitted = [e for e in same if e["kind"] == 8 and v["held"] <= e["ns"] <= v["work_end"]]
        check(admitted, "no observed extra slice in designated positive-control trial")
        for e in admitted:
            pending = [w for w in ww if w["req"] <= begins[w["tid"]] <= e["ns"] < w["acq"]]
            check(e["backend"] == v["lock"] and pending and e["result"] == 120 and e["site"] in (1,2,4) and e["before"] < e["after"], "action eligibility")
            actions.append(dict(**base, trial=v["trial"], ns=e["ns"], lock=hex(v["lock"]), owner=v["owner"],
                                waiter_ids=" ".join(str(w["tid"]) for w in pending), site=e["site"],
                                before=e["before"], after=e["after"], delta=e["after"]-e["before"]))
        checks.append(dict(**base, trial=v["trial"], lock=hex(v["lock"]), owner=v["owner"],
                           waited=len(begins), max_sleep_oncpu=v["max_sleep_oncpu"], slice_changes=len(admitted)))
    counts = Counter(e["kind"] for e in events)
    summary.update(records=len(events), fifo_edges=len(fifo), donated_fifo=8*expect_pi, positive_actions=len(actions),
                   wrong_backend=sum(e["kind"]==10 and e["site"]==0 and e["before"] and e["before"]!=e["backend"] and e["result"]>=0 for e in events),
                   wrong_flags=sum(e["kind"]==10 and e["site"]==0 and e["before"]==e["backend"] and e["result"]>=0 for e in events),
                   stale_owner=sum(e["kind"]==10 and e["result"]==-2 for e in events),
                   skipped_matching=counts[6], skipped_class=counts[7])
    join_interruptible(events)
    if identity.get("pressure"):
        from pressure import check_pressure
        summary["source_verified"] = check_pressure(text)
    return summary,fifo,actions,checks


def replay(directory, out):
    freeze = json.loads((directory / "freeze.json").read_text())
    if "interruptible" in freeze:
        check(digest(directory/"freeze.json") == (directory/"freeze.sha256").read_text().strip(), "freeze identity")
    plans = freeze["plans"]
    arms = set(freeze["images"])
    repetitions = int(freeze.get("repetitions", 2))
    check(arms in ({"native", "pi"}, {"native", "mutex-only"}) and repetitions > 0 and plans and len({x["stem"] for x in plans}) == len(plans), "unique plan")
    check(Counter((x["arm"], x["mode"]) for x in plans) == Counter({(a,m): repetitions for a in arms for m in ("trace","on","off")}), "complete cells")
    check({x["stem"] for x in plans} == {p.parent.name for p in directory.glob("*/serial.txt")}, "complete archive")
    if "interruptible" in freeze:
        digests=[digest(directory/x["stem"]/"serial.txt") for x in plans]
        check(len(set(digests))==len(digests), "repeated serial")
    rows = [[],[],[],[]]
    seen, initrds = set(), set()
    for x in plans:
        path = directory / x["stem"]
        meta = json.loads((path/"boot.json").read_text())
        check(meta["serial_sha"] not in seen,"repeated serial")
        seen.add(meta["serial_sha"])
        initrds.add(meta["initrd_sha"])
        if "interruptible" in freeze:
            check(meta["initrd_sha"] == freeze["initrd_sha"], "frozen initramfs")
        result = inspect(path,x["arm"],x["mode"],freeze)
        rows[0].append(result[0])
        for idx in range(1,4):
            rows[idx].extend(result[idx])
    check(len(initrds) == 1,"identical initramfs")
    artifact_path = directory.parent / "artifacts.json"
    if artifact_path.exists():
        artifacts = json.loads(artifact_path.read_text())
        check(initrds == {artifacts["initrd_sha"]}, "archived PID1 and executable")
        check(freeze["elf_sha"] == artifacts["elf_sha"] and freeze["object_sha"] == artifacts["object_sha"], "object identity")
        check(all(freeze["images"][a] == artifacts["images"][a] for a in arms), "published kernel identity")
    out.mkdir(parents=True,exist_ok=False)
    for name, table in zip(("boots","fifo","slices","ordinary"),rows):
        columns = list(dict.fromkeys(k for row in table for k in row))
        with (out/(name+".csv")).open("w",newline="") as stream:
            writer=csv.DictWriter(stream,fieldnames=columns)
            writer.writeheader()
            writer.writerows(table)
    print(f"{len(plans)} cold boots; {len(rows[1])} traced FIFO waits; {len(rows[2])} same-object slice increases")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("matrix",type=Path)
    p.add_argument("out",type=Path)
    a=p.parse_args()
    replay(a.matrix,a.out)
