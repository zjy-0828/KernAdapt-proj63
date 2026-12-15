"""Strict offline verifier for ONE proposed ordinary writer rwsem AB/BA pilot.
No launcher. Nothing in this module accepts or emits a full #19 verdict.
"""
import ast
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parent
REF = ROOT.parent / "rwsem-pinned-reference"
PROFILE = "rwsem-0005-abba-v1"
ORDER = ((1, "off"), (1, "on"), (2, "on"), (2, "off"))
CASES = ("writer_reader", "writer_writer", "cancel", "readers", "downgrade", "nonowner")
RAW, BATCH = 128 * 1024, 1024 * 1024
NS = 10**9
PINS = {
    "measurement.py": "f65a80015a0614018ae57e46939de471a3c8a649ec66d26f7c13d11974865787",
    "analysis": "e57d64e36d243ce451699458ff8d24ed672a0685859a7628f0e222f8afe03e77",
    "guest-init": "2af3391682da63447f6c8807b71cbf6e2153a711777f562cb7c66a1ef188ee49",
    "run.json": "4299c267f64bc9476f9d3cc0de24675cc86eef45c4532752e7591122d02c5cc6",
    "preflight": "63ca161d62193b5de6a0ad0d6bddc49b3f3fca74690d6af86f9028f091ace8a0",
    "fixture": "1a8352103228be2af86b230cd11039f3a115d4bf7ac952fe8e3dea093f2e2521",
    "generator": "b7fecd25c9c75bb7ec21e82fd28c1e0ae5cf7b11915991e666bd4bb510b00cc5",
    "init.c": "342888bb08999004bbc78b0b67fc36c6755725611c2819c90dd1b9e9434435ce",
    "qemu": "d3c1a558ad220e77a4412048c8d96b44f8c2b41c7ad2a4ecfe522a4b122fe067",
    "bios": "fc6d2ea888862e6b26d53fb877ab712324726eb8f44eb6baf076c64a31f1c3fb",
    "off": "9db8f210d6b3f41cb83a71dc81ff841d7ab842247181e2a90fce4e08f382f13d",
    "on": "8f4da2d9f886fefbea2e5d42aab03a9738e173c61ac11d3d78f7f5305f13f7ac",
}
CMD = "console=ttyS0,115200 loglevel=7 rdinit=/init panic=1 oops=panic nokaslr"
ENV = "P63_GUEST release=6.18.0 online=0-1 sched_ext=absent"
FAULT = re.compile(r"Kernel panic|BUG:|WARNING\b|DEBUG_LOCKS_WARN_ON|possible (?:circular locking|recursive locking)|"
                   r"turning off the locking correctness validator|lockdep is turned off|soft lockup|hard lockup|"
                   r"rcu:.*(?:stall|starved)|scheduling while atomic|Call Trace:|Oops(?![=])|Invalid wait context|"
                   r"timed out|timeout\b|KASAN:|KCSAN:|UBSAN:|messages? (?:dropped|lost)|dropped messages?", re.I)
EVENT = re.compile(r"P63RW case=(\w+) event=(\w+) role=(\w+) tid=([1-9]\d*) cpu=(\d+) base=(\d+) eff=(\d+) "
                   r"readers=(\d+) writers=(\d+) value=(-?\d+)", re.ASCII)


def need(ok, why):
    if not ok:
        raise ValueError(why)


def digest(raw):
    return sha256(raw).hexdigest()


def load_check():
    """Only load the unchanged pure checker from exact pinned bytes; no imports from the old lab."""
    for key in ("analysis", "run.json", "guest-init"):
        need(digest((REF / ("analyze.py" if key == "analysis" else key)).read_bytes()) == PINS[key], key)
    raw = (REF / "measurement.py").read_bytes()
    need(digest(raw) == PINS["measurement.py"], "historical checker")
    [node] = [n for n in ast.parse(raw).body if isinstance(n, ast.FunctionDef) and n.name == "check_case"]
    scope = {}
    exec(compile(ast.Module([node], type_ignores=[]), "pinned/check_case", "exec"), scope)
    return scope["check_case"]


def nonce(token):
    need(str(uuid.UUID(token)) == token and uuid.UUID(token).version == 4, "canonical UUIDv4")


def command(token):
    nonce(token)
    return CMD + " proj63.audit=" + token + " proj63.rwsem=1"


def argv(group, token):
    return ["QEMU", "-L", "DATA", "-bios", "BIOS", "-accel", "tcg,thread=multi", "-machine", "pc",
            "-cpu", "max", "-smp", "2", "-m", "384", "-nodefaults", "-no-user-config", "-nic", "none",
            "-display", "none", "-monitor", "none", "-serial", "stdio", "-no-reboot", "-uuid", token,
            "-kernel", group + "/bzImage", "-initrd", "COMMON", "-append", command(token)]


def model(case, group, early, fast=False):
    """Exact worker ledger. Only the two public-release/arrival races are unordered.
    'early': successor enters before prior writer/last-reader release log.
    'fast': H enters before the downgrade completion log.
    """
    need(group in ("off", "on") and case in CASES, "arm or case")
    base = dict(L=79, H=19, M=39, R1=79, R2=59, W=39 if case == "downgrade" else 19)
    rows = []
    def add(role, event, held, value=0, boost=None):
        eff = boost if boost and group == "on" else base[role]
        readers, writers = {"-": (0, 0), "w": (0, 1), "r": (1, 0), "rr": (2, 0)}[held]
        rows.append((role, event, base[role], eff, readers, writers, value))
    def waiter(role, held, state=2):
        add(role, "attempt", held)
        add(role, "blocked", held, state)
    def transfer(owner, waiter, held="w", phase="released"):
        if early:
            add(waiter, "entered", held)
            add(owner, phase, held)
        else:
            add(owner, phase, "-")
            add(waiter, "entered", held)
        add(waiter, "leaving", held)
        add(waiter, "released", "-")
    if case in ("writer_reader", "writer_writer", "cancel", "downgrade"):
        add("L", "attempt", "-")
        add("L", "entered", "w")
        if case.startswith("writer_"):
            add("L", "try_mask", "w")
        if case == "cancel":
            waiter("M", "w", 258)
            add("L", "with_mid", "w", 1, 39)
        waiter("H", "w", 1 if case == "cancel" else 2)
        add("L", "with_high", "w", 1, 19)
        if case.startswith("writer_"):
            add("L", "leaving", "w", boost=19)
            transfer("L", "H", "r" if case == "writer_reader" else "w")
        elif case == "cancel":
            add("H", "interrupted", "w", -4)
            add("L", "after_high_cancel", "w", 1, 39)
            add("M", "interrupted", "w", -4)
            add("L", "after_mid_cancel", "w", 1)
            add("L", "leaving", "w")
            add("L", "released", "-")
        else:
            if fast:
                add("H", "entered", "rr")
                add("L", "downgraded", "rr")
            else:
                add("L", "downgraded", "r")
                add("H", "entered", "rr")
            waiter("W", "rr")
            add("L", "shared", "rr")
            add("H", "shared", "rr")
            add("H", "leaving", "rr")
            add("H", "released", "r")
            add("L", "leaving", "r")
            transfer("L", "W")
    else:
        add("R1", "attempt", "-")
        add("R1", "entered", "r")
        if case == "readers":
            add("R2", "attempt", "r")
            add("R2", "entered", "rr")
            waiter("W", "rr")
            add("R1", "with_writer", "rr")
            add("R2", "with_writer", "rr")
            add("R2", "leaving", "rr")
            add("R2", "released", "r")
            add("R1", "last_reader", "r")
            add("R1", "leaving", "r")
            transfer("R1", "W")
        else:
            waiter("W", "r")
            add("R2", "attempt", "r")
            transfer("R2", "W", phase="nonowner_put")
    return rows


def semantic(case, group, events, check_case):
    errors = check_case(case, group, events)
    need(not errors, "original check_case "+case+": "+"; ".join(errors))
    rows = [tuple(e[k] for k in ("role", "event", "base", "eff", "readers", "writers", "value"))
            for e in events]
    need(any(rows == model(case, group, a, b) for a in (False, True) for b in (False, True)),
         "unexpected order, occupancy, worker or sample: "+case)


def serial(raw, group, uid, check_case):
    need(0 < len(raw) <= RAW and raw.endswith(b"\n") and b"\x00" not in raw, "size/termination")
    text = raw.decode("utf-8").replace("\r\n", "\n")
    need(not re.search(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", text) and not FAULT.search(text), "bad boot diagnostic")
    lines = [re.sub(r"^\[ *\d+\.\d+\] +", "", s) for s in text[:-1].split("\n")]
    def one(prefix, target=None):
        positions = [i for i,s in enumerate(lines) if s.startswith(prefix)]
        need(len(positions) == 1 and (target is None or lines[positions[0]] == target), "missing/duplicate "+prefix)
        return positions[0]
    cmd = command(uid)
    version = one("Linux version ")
    need(lines[version].startswith("Linux version 6.18.0 "), "wrong release")
    activation = one("smpboot: Total of ")
    need(lines[activation].startswith("smpboot: Total of 2 processors activated ("), "vCPUs")
    begin = one("P63RW_BEGIN", "P63RW_BEGIN pi="+str(int(group == "on")))
    power = one("reboot:", "reboot: Power down")
    need(version < one("Command line:", "Command line: "+cmd) <
         one("Kernel command line:", "Kernel command line: "+cmd) <
         one("smp: Brought up", "smp: Brought up 1 node, 2 CPUs") < activation < begin, "boot order")
    need(text.count("proj63.audit=") == 2 and text.count(uid) == 3, "unexpected nonce occurrence")
    need(power == len(lines)-1, "unexpected tail")
    ncase, events, seq, end = 0, [], 0, begin
    for i, s in enumerate(lines):
        if "P63" not in s.upper():
            continue
        need("\t" not in s and s.startswith("P63") and s.count("P63") == 1, "foreign marker")
        if i == begin or s in (ENV, "P63_ABBA pid=1 audit="+uid, "P63_POWEROFF"):
            continue
        need(i > begin and ncase < 6, "foreign or extra marker")
        case = CASES[ncase]
        if s == "P63RW_END case="+case+" violations=0":
            semantic(case, group, events, check_case)
            ncase, events, end = ncase+1, [], i
            continue
        m = EVENT.fullmatch(s)
        need(m and m[1] == case, "invalid case/event/violation")
        name, role, *values = m.groups()[1:]
        need(all(str(int(v)) == v for v in values), "noncanonical number")
        seq += 1
        events.append(dict(case=case, role=role, event=name, seq=seq,
                           **dict(zip(("tid","cpu","base","eff","readers","writers","value"), map(int, values)))))
    need(ncase == 6 and not events and seq == 79, "missing cases")
    need(end < one("Run /init", "Run /init as init process") < one("P63_GUEST", ENV) <
         one("P63_ABBA", "P63_ABBA pid=1 audit="+uid) < one("P63_POWEROFF", "P63_POWEROFF") < power,
         "guest completion order")
    return ncase


def canonical(obj):
    return (json.dumps(obj, sort_keys=True, allow_nan=False, separators=(",", ":"))+"\n").encode()


def read(raw):
    obj = json.loads(raw)
    need(canonical(obj) == raw, "noncanonical, duplicate fields, or damaged JSON")
    return obj


def sha(value):
    need(isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value), "invalid SHA256")
    return value


def stamp(s):
    t = datetime.fromisoformat(s)
    need(t.tzinfo == timezone.utc and t.isoformat(timespec="microseconds") == s, "UTC stamp")
    return t


def proposal(inputs, tokens, batch, started):
    nonce(batch)
    stamp(started)
    need(len(tokens) == 4 and len(set(tokens+[batch])) == 5, "repeated boot or batch nonce")
    tasks = []
    for i, ((pair, arm), uid) in enumerate(zip(ORDER, tokens, strict=True), 1):
        tasks.append(dict(index=i, pair=pair, arm=arm, nonce=uid, command=argv(arm, uid),
                          image=sha(inputs["images"][arm]), config=PINS[arm], initrd=sha(inputs["initrd"])))
    need(inputs["images"]["on"] != inputs["images"]["off"], "identical kernels")
    return dict(profile=PROFILE, inputs=inputs, batch=batch, frozen_utc=started, tasks=tasks,
                stop_s=40, grace_s=5, total_s=185, raw_bytes=RAW, metadata_bytes=8192, batch_bytes=BATCH)


def verify(inputs, plan_raw, plan_digest, files, sealed_digest):
    """Verify canonical, precommitted plan + all four immutable boot receipts and final seal.
    The caller supplies previously recorded digests independently of the files under review.
    """
    need(digest(plan_raw) == sha(plan_digest), "changed plan")
    need(len(plan_raw) <= 16384 and len(plan_raw)+sum(map(len, files.values())) <= BATCH, "batch size")
    plan = read(plan_raw)
    tasks = plan["tasks"]
    need(plan_raw == canonical(proposal(inputs, [t["nonce"] for t in tasks], plan["batch"],
                                      plan["frozen_utc"])), "plan not frozen AB/BA or input mismatch")
    expected = {"seal.json"}
    for t in tasks:
        expected.update(f"{t['index']:02d}-{t['arm']}."+ext for ext in ("json", "serial"))
    need(set(files) == expected and len(files["seal.json"]) <= 8192 and digest(files["seal.json"]) == sha(sealed_digest), "file set or seal")
    previous, end = plan_digest, 0
    utc = stamp(plan["frozen_utc"])
    check_case = load_check()
    raw_hashes = set()
    first = None
    for task in tasks:
        stem = f"{task['index']:02d}-{task['arm']}"
        raw, meta = files[stem+".serial"], files[stem+".json"]
        need(len(meta) <= 8192 and digest(raw) not in raw_hashes, "duplicated serial or metadata size")
        raw_hashes.add(digest(raw))
        row = read(meta)
        a,b = row["start_ns"],row["end_ns"]
        start,finish = stamp(row["start_utc"]),stamp(row["end_utc"])
        if first is None:
            first, anchor = start, a
        need(type(a) is int and type(b) is int and end <= a < b <= 185*NS and b-a <= 40*NS, "boot clock")
        need(utc <= start < finish and (finish-start).total_seconds() <= 40, "boot UTC")
        need(abs((finish-start).total_seconds()-(b-a)/NS) < .1, "duration mismatch")
        need(abs((start-first).total_seconds()-(a-anchor)/NS) < .1,
             "inter-boot clock mismatch")
        need(meta == canonical(dict(task=task, previous=previous, plan=plan_digest,
            start_ns=a, end_ns=b, start_utc=row["start_utc"], end_utc=row["end_utc"],
            status="exited", returncode=0, serial=digest(raw), serial_bytes=len(raw),
            inputs_before=digest(canonical(inputs)), inputs_after=digest(canonical(inputs)))), "bad receipt")
        serial(raw, task["arm"], task["nonce"], check_case)
        previous, end, utc = digest(meta), b, finish
    seal = read(files["seal.json"])
    when = stamp(seal["end_utc"])
    total = seal["elapsed_ns"]
    need(type(total) is int and end <= total <= 185*NS and when >= utc and
         abs((when-first).total_seconds()-(total-anchor)/NS) < .1 and
         (when-first).total_seconds() <= 185, "batch deadline")
    need(files["seal.json"] == canonical(dict(plan=plan_digest, final=previous, count=4,
                                             end_utc=seal["end_utc"], elapsed_ns=total)), "seal schema")
    return 4, 24


PINS.update({
    "compile": "64b67675f723cea4d0a744d909ed8b50c45eb2b32e1f938daef51e9a0a681a30",
    "init": "b07b5c595b17a1d27747c04974418ad72e64507a08f1c5ae4ae89de56faf4c69",
    "spec": "abad5a72366e0e1a2954e7893f79eac7153f6baa42b1d847a5123377f3c76eb5",
    "qemu_files": "6b87ba4c1a2f850fc816e2daf0753a4f31701377ed296e5964f6724075cd02c2",
    "kit": "6966ba6988d88921a106f2bf2264cd02196e39a2f84f2917f02ea81af4b466fb",
})
Q = ROOT.parents[1] / "proj63-resume/qemu/qemu-root"
BUILD = ROOT.parent / "rwsem-pair-plan"


def file(f, expected):
    need(f.is_file() and f.resolve() == f and digest(f.read_bytes()) == sha(expected), "digest "+f.name)


def static():
    init = ROOT.parent / "rwsem-init-only"
    specs = ROOT.parent / "rwsem-config.CowLyAix"
    for path, key in ((ROOT/"init.c", "init.c"), (ROOT/"initramfs.list", "spec"),
                      (init/"init", "init"), (init/"compile.json", "compile"),
                      (specs/"config.json", "preflight"),
                      (Q/"usr/bin/qemu-system-x86_64", "qemu"),
                      (Q/"usr/share/seabios/bios-256k.bin", "bios")):
        file(path, PINS[key])
    assets = sha256()
    for sub in ("usr/share/qemu", "usr/lib/x86_64-linux-gnu"):
        for path in sorted((Q/sub).rglob("*")):
            if path.is_file():
                need(path.resolve().is_relative_to(Q), "QEMU asset path")
                assets.update((str(path.relative_to(Q))+"  "+digest(path.read_bytes())+"\n").encode())
    need(assets.hexdigest() == PINS["qemu_files"], "QEMU local assets")


def cpio(raw):
    need(0 < len(raw) < 1024*1024 and len(raw)%512 == 0, "CPIO size")
    expected = [("init",0o100755,0,0),("dev",0o40755,0,0),("dev/console",0o20600,5,1),
                ("proc",0o40755,0,0),("sys",0o40755,0,0),("TRAILER!!!",0,0,0)]
    offset = 0
    for name, mode, major, minor in expected:
        hdr = raw[offset:offset+110]
        need(re.fullmatch(b"070701[0-9a-fA-F]{104}", hdr), "newc header")
        fields = [int(hdr[i:i+8],16) for i in range(6,110,8)]
        need(fields[1:4] == [mode,0,0] and fields[9:11] == [major,minor]
             and fields[11] == len(name)+1 and fields[12] == 0, "newc member "+name)
        offset += 110
        end = offset+fields[11]
        need(raw[offset:end] == name.encode()+b"\0", "newc path")
        offset = (end+3)&~3
        end = offset+fields[6]
        need(end <= len(raw) and fields[5] == 0, "newc bounds or timestamp")
        if name == "init":
            need(digest(raw[offset:end]) == PINS["init"] and fields[4] == 1, "newc /init")
        else:
            need(end == offset, "unexpected payload")
        offset = (end+3)&~3
    need(len(raw)-offset < 512 and not any(raw[offset:]), "newc trailer")


def manifest(d, expected):
    f = d / "SHA256SUMS"
    file(f, expected)
    members = set()
    for line in f.read_text().splitlines():
        h,n = line.split("  ",1)
        need(n not in members and (d/n).resolve().is_relative_to(d), "manifest path")
        file(d/n,h)
        members.add(n)
    return members


def binding(build_digest, pair_digest, guard_digest, initrd, initrd_digest):
    """Production inputs must be checked externally before making or accepting a plan."""
    import runpy
    static()
    load_check()
    need(manifest(BUILD, build_digest) == {"README.md","contract.py","build.py","test_contract.py"}, "builder")
    kit = ROOT.parents[1]/"proj63-handoff-1215/p0-source"
    need("rebuild.py" in manifest(kit, PINS["kit"]), "pinned source kit")
    link = ROOT.parent/("rwsem-link."+build_digest[:14])
    guard = link/"guard.json"
    file(guard, guard_digest)
    meta = json.loads(guard.read_bytes())
    need(meta["profile"] == PROFILE and meta["plan"] == build_digest and meta["receipt"] == pair_digest
         and meta["status"] == "BUILT_NO_BOOT" and meta["exit"] == 0, "build guard")
    pair = link/"pair"
    manifest(pair, pair_digest)
    runpy.run_path(str(BUILD/"build.py"))["verify"](pair, pair_digest, build_digest)
    q = json.loads((pair/"pair.json").read_bytes())
    config = json.loads((ROOT.parent/"rwsem-config.CowLyAix/config.json").read_bytes())
    need(q["source"] == config["source"] and q["fixture"] == PINS["fixture"] and
         q["generator"] == PINS["generator"] and q["patches"] == config["patches"], "source provenance")
    images = {}
    for arm in ("off", "on"):
        file(pair/arm/".config", PINS[arm])
        images[arm] = digest((pair/arm/"bzImage").read_bytes())
    file(initrd, initrd_digest)
    cpio(initrd.read_bytes())
    return dict(build=build_digest, pair=pair_digest, guard=guard_digest, images=images, initrd=initrd_digest,
                inputs=PINS.copy(), verifier=digest((ROOT/"gate.py").read_bytes()))
