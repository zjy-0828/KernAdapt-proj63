"""Recheck frozen KVM records offline. Never launch a guest or rank candidates."""
import hashlib
import json
import re
import runpy
import statistics
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
STORE = ROOT / "evidence/proj63/2026-12-16-kvm"
INDEX = "07e60ff703f054ec464708d7fb450f5c30c1ff8c42a58df7566fb945dd347572"
CHANNELS = {"serial", "stderr", "qmp", "qmp-tx"}
check_chain = runpy.run_path(str(ROOT / "tests/proj63/mutex-vm/chain_checks.py"))["check_chain"]


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def check_boot(name, entry, terminal, raw):
    require(digest(terminal) == entry["terminal"], "terminal identity")
    t = json.loads(terminal)
    require(t["status"] == entry["status"] and t["measurements"] == 0 and
            t["formal_timing_eligible"] is False, "wrong classification")
    require(t["closure"] == "natural_rc0_all_eof" and not raw["stderr"], "incomplete exit")
    require(set(raw) == CHANNELS and t["raw_sha256"] ==
            {k: digest(v) for k, v in raw.items()}, "channel hash")
    require(digest(raw["serial"]) == entry["serial"], "serial identity")
    tx = list(map(json.loads, raw["qmp-tx"].splitlines()))
    rx = list(map(json.loads, raw["qmp"].splitlines()))
    commands = ("qmp_capabilities", "query-kvm", "query-status", "query-cpus-fast", "cont")
    require(tx == [{"execute": cmd, "id": entry["nonce"] + ":" + cmd} for cmd in commands] and
            [r["id"] for r in rx if "id" in r] == [r["id"] for r in tx], "QMP request order")
    req = [r["id"] for r in tx if r["execute"] == "query-kvm"]
    require(len(req) == 1 and req[0].startswith(entry["nonce"]) and
            [r["return"] for r in rx if r.get("id") == req[0]] ==
            [{"enabled": True, "present": True}], "KVM identity")
    events = [r for r in rx if "event" in r]
    require([r["event"] for r in events] == ["RESUME", "SHUTDOWN"] and
            events[-1]["data"] == {"guest": True, "reason": "guest-shutdown"}, "QMP exit")
    serial = raw["serial"].decode("ascii")
    require(entry["nonce"] in entry["append"] and
            serial.count("Kernel command line: " + entry["append"]) == 1 and
            serial.strip().endswith("reboot: Power down"), "guest identity or poweroff")
    if name == "focused-rejected":
        require(t["status"] == "HOLD" and 'Unknown kernel command line parameters "nokaslr"' in serial,
                "rejected launch must stay excluded")
    else:
        require(t["status"] != "HOLD" and t.get("error") is None and
                not re.search(r"WARNING:|BUG:|Oops:|Kernel panic|violations=[1-9]", serial),
                "guest diagnostic")
    return serial


def check_events(name, serial):
    markers = {
        "crosscpu": ["lcpu=1 hcpu=0", "single=1 before=79 boost=19 after=79",
                     "words=13579bdf,2468ace0,c001cafe,5a17b00b", "joined=2 clean=1"],
        "dual": ["queue0=H donor0=H bank0=3,3,2 prio0=120,19,120 other1=120",
                 "queue1=H donor1=H bank1=2,3,1 prio1=120,19,120 exclusive=1 data=42", "clean=1"],
        "reader": ["guard_waiter=H donor=H base=120 pi=19 post=120 exclusive=1 data=42"],
        "typed": ["P63TYPED READ generation=1 slot=0 depth=1 cleared=1",
                  "P63TYPED READ generation=2 slot=0 depth=1 cleared=1",
                  "P63TYPED WRITE exclusive=1", "P63TYPED END violations=0"],
        "u02-clock": ["pid=1 clock=kvm-clock event0=lapic-deadline event1=lapic-deadline online=0-1",
                      "P63P POWEROFF"],
        "overlap": ["overlap=1 writer_pre_call_saw_two=1 data=42", "clean=1"],
        "focused": ["P63RW_END case=cancel violations=0", "P63RW_END case=downgrade violations=0"],
        "downgrade": ["actual_next_writer=1", "DRAIN count=1 named=1", "next_entered=0",
                      "P63SD PASS saw=51 committed=52", "gate_empty=1 fifo_empty=1 bank_empty=1"],
        "grant": ["reader_tree=1 reader_fifo=1", "OVERLAP count=2 writer_gate=1 writer_entered=0",
                  "grant=source_inferred", "DRAIN count=1 writer_gate=1 writer_entered=0",
                  "P63SDG PASS reader_saw=51 writer_saw=51 committed=52", "bank_empty=1 exited=2"],
    }
    for marker in markers.get(name, []):
        require(marker in serial, "missing " + marker)
    if name == "focused":
        events = [dict(re.findall(r"(\w+)=(\S+)", line)) for line in serial.splitlines()
                  if "P63RW case=cancel " in line]
        order = [(e["event"], e["role"], e["eff"]) for e in events if e["event"] != "attempt"]
        require(order == [
            ("entered", "L", "79"), ("blocked", "M", "39"), ("with_mid", "L", "39"),
            ("blocked", "H", "19"), ("with_high", "L", "19"), ("interrupted", "H", "19"),
            ("after_high_cancel", "L", "39"), ("interrupted", "M", "39"),
            ("after_mid_cancel", "L", "79"), ("leaving", "L", "79"), ("released", "L", "79")
        ], "wrong cancellation order or residual donation")
        ids = {e["role"]: e["tid"] for e in events}
        require(len(set(ids.values())) == 3 and all(e["tid"] == ids[e["role"]] for e in events)
                and all(e["value"] == "-4" for e in events if e["event"] == "interrupted")
                and all(e["writers"] == "1" and e["readers"] == "0" for e in events[1:-1]),
                "wrong cancel actor or outcome")
        shared = re.findall(r"P63RW case=downgrade event=(downgraded|entered) role=(\w) "
                            r"tid=\d+ cpu=\d+ base=\d+ eff=(\d+) readers=(\d) writers=(\d)", serial)
        require(shared == [("entered", "L", "79", "0", "1"), ("entered", "H", "19", "2", "0"),
                           ("downgraded", "L", "79", "2", "0"), ("entered", "W", "39", "0", "1")],
                "wrong downgrade state")
    if name == "crosscpu":
        roles = re.findall(r"P63XP ROLES ltid=(\d+) htid=(\d+)", serial)
        require(len(roles) == 1 and roles[0][0] != roles[0][1] and
                roles == re.findall(r"P63XP WITNESS owner=(\d+) waiter=(\d+)", serial),
                "wrong cross-CPU roles")
    if name == "p02":
        # Check the functional event sequences only. No comparison is authorized.
        sample(serial, "A", "rtmutex")
        sample(serial, "B", "mutex_pi")
    if name in ("ao1", "rpf1", "v2-release"):
        require("same_lock=1 inherited=1 restored=1 live_slot=0" in serial and
                "P63R2 QUAL mode=witness rc=0" in serial, "writer witness")
    if name in ("singleton-hit", "lp2-hit", "lp0-hit", "lp1-hit"):
        probe = "LP2" if name in ("singleton-hit", "lp2-hit") else "LP1"
        observed = re.findall(probe + r"_HITS i=(\d+) arm=(\w) matches=(\d+)", serial)
        expected = [(str(i), a, str(int(a == "B" and name != "lp0-hit")))
                    for i, a in enumerate("ABABBA")]
        require(observed == expected and "P63P END trials=6" in serial, "wrong hits")
    if name in ("singleton-fallback", "lp2-fallback"):
        require("owner=79:19:79" in serial and
                "order=HW lp1=1 fallback=1 lp2=0 clean=1" in serial, "fallback")
    if name in ("chain", "chain-live"):
        entries = [dict(re.findall(r"(\w+)=(\S+)", line)) for line in serial.splitlines()
                   if "P63 event case=chain_release " in line]
        for e in entries:
            for key in ("lock_id", "tid", "cpu", "ns", "base", "eff", "value"):
                e[key] = int(e[key])
        require("ns=ordinal" in serial and [e["ns"] for e in entries] == list(range(1, 21))
                and not check_chain("chain_release", entries, True, {})
                and "P63C END rc=0 joined=3 clean=1 edges=4" in serial, "chain")
    if name == "progress":
        m = re.search(r"low_saw_reader=1 open=(\d+) cut=(\d+) w0=(\d+) wlow=(\d+) payload=43 clean=1", serial)
        require(m is not None, "writer evidence")
        start, cut, first, low = map(int, m.groups())
        require(start <= first < cut and start <= low < cut, "writer deadline")


def sample(serial, arm, mode):
    rows = []
    trials = serial.split("P63P TRIAL ")[1:]
    require(len(trials) == 6, "trial count")
    for i, (a, trial) in enumerate(zip("ABABBA", trials)):
        require(trial.startswith(f"i={i} warm={int(i < 2)} arm={a} "), "trial order")
        if a != arm or i < 2:
            continue
        require(f"mode={mode} scheme=natural1" in trial.splitlines()[0], "wrong endpoint")
        events = re.findall(r"role=(\w) .*?name=(\w+) ns=(\d+)", trial)
        t = {(role, key): int(ns) for role, key, ns in events}
        require(len(t) == len(events), "duplicate event")
        stamps = [t[k] for k in (("H", "attempt"), ("H", "blocked"), ("L", "work_start"),
                                  ("L", "work_end"), ("H", "acquired"))]
        require(stamps == sorted(stamps), "request timing order")
        rows.append((stamps[-1] - stamps[0], stamps[3] - stamps[2]))
    return [statistics.median(v) for v in zip(*rows)]


def replay(store=STORE):
    index = (store / "index.json").read_bytes()
    require(digest(index) == INDEX, "unexpected index")
    info = json.loads(index)
    boots = info["boots"]
    require(len(boots) == len({b["nonce"] for b in boots.values()}) == 27, "duplicate boot")
    path = store / "boots.zip"
    serials = {}
    with path.open("rb") as src:
        require(digest(src.read()) == info["archive"], "changed archive")
        with zipfile.ZipFile(src) as archive:
            for name, entry in boots.items():
                try:
                    config = entry["config"]
                    require(digest(archive.read(f"config/{config}.config")) == config, "config")
                    raw = {k: archive.read(f"{name}/{k}.raw") for k in CHANNELS}
                    s = check_boot(name, entry, archive.read(f"{name}/terminal.json"), raw)
                    check_events(name, s)
                    serials[name] = s
                except (KeyError, ValueError) as e:
                    raise ValueError(f"{name}: {e}") from e
    print("OFFLINE | 27 archived KVM boots, 108 raw channels | 1 rejected launch retained")
    print("Functional witnesses | writer cancel 79>39>19>39>79 | chain: 20 ordinals each | sequential dual PI | single FIFO grant inferred")
    for prefix, arm, mode in (("u02", "A", "rtmutex"), ("lp2", "B", "mutex_pi")):
        keys = [prefix + "-aa-" + i for i in "12"]
        require(all(boots[keys[0]][f] == boots[keys[1]][f] for f in ("kernel", "config", "initrd")),
                "different inputs")
        (a, x), (b, y) = [sample(serials[k], arm, mode) for k in keys]
        print(f"{prefix} A/A | 2 post-warm observations per boot | wait ns {a:g}/{b:.1f}"
              f" | gap {abs(a-b):.1f} ns, work gap {abs(x-y):.1f} ns"
              f" | max/min - 1 = {max(a,b)/min(a,b)-1:.2%}")
    print("HOLD | 0 admitted timing comparisons | no VM started")


if __name__ == "__main__":
    if len(sys.argv) != 1:
        sys.exit("Offline replay takes no arguments")
    try:
        replay()
    except (ValueError, OSError, KeyError, zipfile.BadZipFile) as exc:
        sys.exit(f"REJECT: {exc}")
