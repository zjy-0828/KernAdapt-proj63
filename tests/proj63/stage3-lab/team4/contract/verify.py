#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Strict local evidence review. Does not start a VM or build anything."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

OUT = Path(sys.argv[1]).resolve()
S = OUT.parents[2]
REF = S / "team4/smoke02/11111-11"
B = REF / "build"
KO = OUT / "module/ka_contract.ko"
PINS = {
    "bzImage": "33f7f1802ee4cf2f397e62e6a1084a88807b91adc2f5354337570056aec0eaf3",
    ".config": "a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb",
    "Module.symvers": "f4b036a7c9fc88cab0b7b7c72ce7c670ed60efbac01d40f8a172c2d15149421b",
    "System.map": "457538108d568a7907c056c3df9d6f40270edb8b6bb883af8717794b8f933c25",
}
BAD = re.compile(r"WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|FAIL|possible (?:recursive|circular) locking|"
                 r"turning off the locking correctness validator|inconsistent lock state|bad unlock balance|"
                 r"INFO: task .* blocked|scheduling while atomic|Unknown symbol|invalid module format|"
                 r"disagrees about version|insmod:|rmmod:|KA_CONFIG |KA_WW ")


def need(ok, text):
    if not ok:
        raise ValueError(text)


def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def load(p):
    return json.loads(p.read_bytes())


def module():
    for name, digest in PINS.items():
        need(sha(B / name) == digest, name)
    inputs = {}
    for row in (OUT / "inputs.sha256").read_text().splitlines():
        digest, path = row.split(None, 1)
        name = Path(path).name
        need(name not in inputs and sha(Path(path)) == digest, path)
        inputs[name] = digest
    for file in (OUT/"init",OUT/"run.sh",OUT/"verify.py",OUT/"module/Makefile",OUT/"module/ka_contract.c"):
        need(sha(file) == inputs[file.name], file.name)
    log = (OUT / "build.log").read_text()
    need(not re.search(r"\b(?:warning|error|fatal error):|undefined reference|modpost: .*undefined",log,re.I),
         "build warnings")
    for action,target in (("CC","ka_contract.o"),("LD","ka_contract.ko")):
        need(re.search(r"\b"+action+r"\s+\[M\]\s+(?:\S*/)?"+re.escape(target)+r"$",log,re.M),target)
    nm = subprocess.check_output(["nm","-u",str(KO)])
    need(nm == (OUT/"imports").read_bytes(), "module imports log")
    imported = {line.split()[1] for line in nm.decode().splitlines() if line.split()[0] == "U"}
    exported = {fields[1] for line in (B/"Module.symvers").read_text().splitlines()
                if len(fields := line.split()) >= 4 and fields[2] == "vmlinux"}
    wanted = set("lock_is_held_type debug_locks __init_rwsem rt_mutex_base_init "
                 "__proj63_init_rwsem_reader_bank down_read down_read_nested up_read "
                 "down_read_non_owner up_read_non_owner down_read_trylock down_write up_write "
                 "kthread_create_on_node kthread_stop_put".split())
    need(wanted <= imported <= exported, ("module symbols",wanted-imported,imported-exported))
    need(re.search(r"^vermagic:\s+6\.18\.0 SMP preempt mod_unload\s*$",
                   (OUT/"modinfo").read_text(),re.M), "module version")
    return dict(module=sha(KO),source=inputs["ka_contract.c"],imports=sorted(imported))


def cpio(d, mode):
    data = (d/"root.cpio").read_bytes()
    members = {}
    pos = 0
    while True:
        hdr = data[pos:pos+110]
        need(len(hdr) == 110 and hdr[:6] in (b"070701",b"070702"),"newc header")
        size, length = int(hdr[54:62],16), int(hdr[94:102],16)
        pos += 110
        need(length and data[pos+length-1] == 0,"cpio name")
        name = data[pos:pos+length-1].decode().lstrip("/")
        pos = (pos + length + 3) & ~3
        need(name not in members and pos+size <= len(data),"cpio duplicate or truncated")
        if name == "TRAILER!!!":
            need(size == 0 and not any(data[pos:]),"cpio tail")
            break
        members[name] = data[pos:pos+size]
        pos = (pos + size + 3) & ~3
    need(set(members) == {"bin","bin/busybox","bin/sh","dev","dev/console","init","mode","ka_contract.ko"},
         "guest inventory")
    need(members["ka_contract.ko"] == KO.read_bytes() and members["init"] == (OUT/"init").read_bytes(),
         "ramdisk module/init")
    need(members["mode"] == (d/"mode").read_bytes() == f"{mode}\n".encode(),"ramdisk mode")
    need(members["bin/busybox"] == Path("/usr/bin/busybox").read_bytes(),"busybox")


def serial(raw, mode):
    need(not BAD.search(raw), "kernel diagnostic or unrelated suite")
    lines = []
    for line in raw.splitlines():
        if "KA_CT" in line or "KA_GUEST_DONE" in line:
            m = re.fullmatch(r"(?:\[\s*[0-9.]+\] )?(?:ka_contract: )?"
                             r"(KA_CT .+|KA_CT_INIT_OK|KA_GUEST_DONE)",line)
            need(m, ("malformed",line))
            lines.append(m[1])
    need(lines,"no serial evidence")
    m = re.fullmatch(r"KA_CT START mode=(\d+) current=(\d+) peer=(\d+) "
                     r"a=([0-9a-f]{16}) b=([0-9a-f]{16}) cpus=4 debug=1",lines[0])
    need(m and m[1] == str(mode), "guest mode")
    pid,peer = map(int,(m[2],m[3]))
    objs = [m[4],m[5]]
    need(pid != peer and min(pid,peer) > 0 and objs[0] != objs[1] and
         all(int(x,16) >= 1<<63 and int(x,16)%4 == 0 for x in objs),"identities")
    expected = [lines[0]]
    if mode == 1:
        expected += [
            f"KA_CT NEST pid={pid} map=1,1 count=1,1 depth=1,1 owners=1,1",
            "KA_CT REJECT scope=fixture mix=-22 recurse=-35 object=-18 foreign=-1 "
            "transfer=-22 twice=-2 inverse=-22 plain=-22",
            f"KA_CT ANON try_map=1 nonowner_map=0 releaser={peer} transfer_rc=0",
            "KA_CT PAIRS rounds=1000"]
    else:
        for idx,obj in enumerate(objs):
            expected.extend([f"KA_CT QUEUE id={idx} obj={obj} peer={peer} fifo=1 guard=1 repeat=-35 opposite_empty=1",
                             f"KA_CT DRAINED id={idx} rounds=100 empty=1,1"])
    expected.extend([f"KA_CT END mode={mode} debug=1 empty=1,1",
                     "KA_CT UNLOAD debug=1 empty=1,1","KA_CT_INIT_OK","KA_GUEST_DONE"])
    need(lines == expected, ("records",lines,expected))
    return dict(owner=pid,peer=peer,objects=objs)


def mutations(raw, mode):
    cases = [("debug=1","debug=0"),("empty=1,1","empty=1,0"),("KA_CT UNLOAD","KA_CT SKIP")]
    if mode == 1:
        cases += [("foreign=-1","foreign=0"),("rounds=1000","rounds=999"),
                  ("depth=1,1","depth=2,1"),("nonowner_map=0","nonowner_map=1"),
                  ("transfer_rc=0","transfer_rc=-1")]
    else:
        cases += [("fifo=1","fifo=0"),("guard=1","guard=0"),("repeat=-35","repeat=0"),
                  ("opposite_empty=1","opposite_empty=0"),("id=1 rounds=100","id=1 rounds=99")]
    for old,new in cases:
        need(old in raw,old)
        try:
            serial(raw.replace(old,new,1), mode)
        except ValueError:
            continue
        raise ValueError("accepted " + new)
    return [new for _,new in cases]

def guest(mode):
    d = OUT / f"mode-{mode}"
    g = d/"guest"
    cpio(d, mode)
    initial, result = load(g/"identity.json"),load(g/"result.json")
    need(initial["ok"] is False and result["ok"] is True and result["exit"] == 0 and
         all(result[k] == v for k,v in initial.items() if k != "ok"), "guest exit/identity")
    ref = load(REF/"guest-1/result.json")
    need(result["kernel"] == PINS["bzImage"] and result["initrd"] == sha(d/"root.cpio")
         and result["cpus"] == 4 and result["bios"] == ref["bios"] and result["qemu"] == ref["qemu"],
         "kernel/ramdisk/platform")
    need(result["end"] > result["start"] > 0 and result["boot"] == sha(OUT/"boot-id"),"wall/host clock")
    clock = load(g/"monotonic.json")
    need(clock["boot"] == result["boot"] and clock["clock"] == "CLOCK_MONOTONIC" and
         clock["end"] > clock["start"] > 0, "monotonic")
    expected = list(ref["cmd"])
    expected[expected.index("-initrd")+1] = str(d/"root.cpio")
    expected[expected.index("-append")+1] = "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr rdinit=/init"
    need(result["cmd"] == expected, "unexpected QEMU arguments")
    qmp = [json.loads(x) for x in (g/"qmp.jsonl").read_text().splitlines()]
    cmds = [m for m in qmp if "execute" in m]
    need([m["execute"] for m in cmds] == ["qmp_capabilities","query-status","query-kvm",
        "query-cpus-fast","cont","quit"], "QMP protocol")
    answers = [m for m in qmp if "return" in m]
    need([m["id"] for m in answers] == [m["id"] for m in cmds] == list(range(1,7))
         and answers[1]["return"]["running"] is False and answers[2]["return"]["enabled"] is True
         and not any("error" in m for m in qmp),"QMP status/KVM")
    cpus = answers[3]["return"]
    pins = {str(cpu["thread-id"]):2+2*cpu["cpu-index"] for cpu in cpus}
    before, after = load(g/"schedstat.before.json"),load(g/"schedstat.after.json")
    need(len(cpus)==4 and len(pins)==4 and set(pins.values()) == {2,4,6,8} and
         len(before)==5 and set(pins) < set(before),"vCPU mapping")
    pins[next(iter(set(before)-set(pins)))] = 0
    for snap in (before,after):
        need(set(snap) == set(pins) and
             all(snap[k]["cpu"]==v and snap[k]["affinity"]==[v] for k,v in pins.items()),"affinity")
    raw = (g/"serial.log").read_text(errors="replace")
    need(raw.count("Kernel command line: "+expected[-1]) == 1,"boot markers")
    state = serial(raw,mode)
    state.update(mode=mode,raw=sha(g/"serial.log"),initrd=result["initrd"],
                 qmp=sha(g/"qmp.jsonl"),clock=clock,mutations=mutations(raw,mode))
    return state


summary = module()
one,two = guest(1),guest(2)
need(one["clock"]["end"] <= two["clock"]["start"] and
     one["raw"] != two["raw"] and one["initrd"] != two["initrd"],"isolation")
summary.update(suite="live rwsem state, fixture rejection only",kernel=PINS["bzImage"],
               config=PINS[".config"],guests=[one,two],pair_rounds=1000,
               queue_rounds_per_direction_per_object=100)
print(json.dumps(summary,indent=2,sort_keys=True))
