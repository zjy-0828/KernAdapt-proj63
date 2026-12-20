#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Independent read-only stage 3 legacy audit after the PID 1 transport change. AI assisted.
--prefix 6 verifies the first six accepted boots plus the separately archived V5 rejection.
No imports from the launcher or prior checkers. No shell, VM, build or network calls.
"""
import argparse
import copy
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

HOME = "/home/zhoujingyi"
ROOT = HOME + "/ka-stage3-1220"
Q = HOME + "/proj63-runtime/qemu/usr"
HOST = "6740a2fa4b85f5fabe9e4e7bdaf44e745ce86636756f63e30b5a6b846c3bfd83"
QEMU = "5ed3c1bb3c9b40aa56d736c03e0d4510749d17c73669219e97a92c8bd70ee66b"
BIOS = "8f27163afee12e1334fa44b108a4bcce81ec06fb3261fbaa8e2543933933f110"
BUSY = "4c6ab30db716b46bac6abb164e38cfb4b70c35fbd714ae872e793cb8eff86cc6"
OFF = "7b56768f624e55a63d64be21ff728dae45d69adbdd0148540086a40dc286711d"
V5 = "6396391ea3da865c05e58a9dffbf36df72b1a710369c938662959f8747d1d331"
FIRST = {"identity.json": "220080e6f1f08fc8394e5a7a4aaaea349c56044fa5ef44fe53d720c5213cb19b",
         "monotonic.json": "5fc852ddb31a6e704f0c62072bf531cdc836df0b071713ba89bc3fb3f0a4c49e",
         "serial.log": "6a41c12381d2cc781f4bae372f6bdb8ef3e1d1b57efed8b54969170a27aa00b8"}
BITS = {"off": "00000", "on": "11111", "A": "11100", "B": "11110"}
OPTS = "MUTEX_PI RWSEM_PI RWSEM_READER_PI RWLOCK_PI RWLOCK_READER_PI".split()
PARAMS = {
    "pair": (2, "proj63.lock=native proj63.chain=1 proj63.rwsem=1",
             ["P63 complete", "P63RW_END case=nonowner"]),
    "old": (4, "proj63.rwlock=1", ["P63TL_NATIVE op=write_bh"]),
    "compat": (4, "ka_compat=1", ["P63COMPAT"]),
    "v5": (6, "", ["P63TR_DONE cases=2 raw=1 legacy=1"])
}
MX = "uncontended inversion multiple cancel fatal chain_release chain_cancel".split()
RS = "writer_reader writer_writer cancel readers downgrade nonowner".split()
TL = "writer_reader writer_writer readers_writer".split()
OPS = "read write read_irqsave write_irqsave read_bh write_bh".split()
FAULT = re.compile(r"Kernel panic|BUG:|WARNING:|Oops:|Call Trace:|(?-i:FAIL)|soft lockup|hard LOCKUP|"
                   r"detected stalls|blocked for more than|sleeping function called|scheduling while atomic|"
                   r"DEBUG_LOCKS_WARN_ON|possible (?:circular locking|recursive locking)|bad unlock balance|"
                   r"inconsistent lock state|turning off the locking correctness validator|messages? dropped", re.I)


def need(ok, why):
    if not ok:
        raise ValueError(why)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def unique(kv):
    d = dict(kv)
    need(len(d) == len(kv), "duplicate key")
    return d


def load(data):
    return json.loads(data, object_pairs_hook=unique)


def plan():
    out = []
    for i in range(1, 21):
        for arm in (("off", "on") if i % 2 else ("on", "off")):
            for mode, n in (("pair", 20), ("old", 10), ("compat", 3)):
                if i <= n:
                    out.append(f"{mode}-{i:02}-{arm}")
        if i in (1, 2):
            out.extend(f"v5-{i:02}-{s}" for s in (["A", "B", "on"] if i == 1 else ["on", "B", "A"]))
    need(len(out) == len(set(out)) == 72, "planned boots")
    return out


def table(p):
    pairs = []
    for line in p.read_text().splitlines():
        h, name = line.split()
        need(re.fullmatch("[a-f0-9]{64}", h), "invalid digest")
        pairs.append((name, h))
    return unique(pairs)


BAD_NAME = "v5-01-A"
BAD_SHA = "5fde2ee27913ce27a65a1f54548b4b2605a0d7e308b2e192a104ac3c0f85caeb"
FRAMED = {
    "old": "4b6df122deb62d78fdf2b17881b9c865e677f9cfae6951f0adb4a25fe8c757e7",
    "v5": "fb2784805d1201a48a699e78be68460fccb96840862b7ee1b0928e83bd5815ef",
}
RT_AUX = "ccb65558fa9399590b3a29dbd426109311e9fcb94eb5a224c33d736506de1e5f"
KERNEL = {"off": OFF,
          "on":"29fdccc6432180f48389e01141d9878faa35b518409a486004e620dced7f6505",
          "A":"e5a9d2bff9c0491125065426af0890ddfdb13e2474248a46981ca84e84a269f7",
          "B":"becc15b6d81d5ed2771c8c86af6ba0b1ac223a946b1c9d073506689a5ca01c25"}
CONFIG = {"off":"95011caadaf6b6dca0037fd4cc11d32581867bd57c88bdd217da16280ec38078",
          "on":"a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb",
          "A":"4b08c2573d7a96c1e1e754c02150f2e0d996a8caee983c99392a3d2b7d004052",
          "B":"14a1ba06ee8a54f3931e3565ce825b0ceca26e6d3a1ce295eed62fbabf768b07"}
PRIOR_RAM = {
    ("off","old"):"9ec71f761288e7fddfe95083135c6ad82333632e4f1104b8fc49953994fa0091",
    ("on","old"):"257badc9c1d26e37fe45f7a7312a3f0fbe3bdb7d2108e850c0a60221f5c08eeb",
    ("A","v5"):"7a3080789b80c8c2ac0b83a14892cbd80ee7743e965f46809450d43cae7302ae",
    ("B","v5"):"1eb4de5054fdcfa46c232a31468238592fcca67cb1396fda98cccac09bb6318d",
    ("on","v5"):"f549ecece460bcffa07c083861d36dbe1e129d0dd689a7834b91197596c8cfda",
}
EARLY = {
    "pair-01-off":FIRST["serial.log"],
    "old-01-off":"ac1a9adc7699879c98b01fcce8be0be525e9eaa23bbf31d18f08739c478a48b6",
    "compat-01-off":"f9a5db7d3f167d7e7f9d22a5572f6645332d2b47745440963898f87f3fb2c097",
    "pair-01-on":"b90b5116b012703169ad088b71e4ef8c86e32ab529b044fc647dbdc8c8c56a82",
    "old-01-on":"550179201e4c1f4627ec451d33c71d50c99a22e810d834de937f2c5fc99c6420",
    "compat-01-on":"186b68ffa24528c7b2a57f5969f51af76579dbff81f8b777265b9a4855e4dccd",
}


def newc(blob, zero_times=False):
    """Parse newc in memory. Retain all metadata except mtime. Do not extract."""
    pos = 0
    result = {}
    while True:
        h = blob[pos:pos+110]
        need(len(h)==110 and h[:6]==b"070701" and re.fullmatch(b"[0-9A-Fa-f]+",h[6:]), "newc header")
        nums = [int(h[k:k+8],16) for k in range(6,110,8)]
        nbytes, namesize = nums[6], nums[11]
        stop = pos+110+namesize
        name = blob[pos+110:stop]
        start = (stop+3)&~3
        pos = (start+nbytes+3)&~3
        need(pos<=len(blob) and namesize>=2 and name.endswith(b"\0") and name.count(b"\0")==1
             and not any(blob[stop:start]) and not any(blob[start+nbytes:pos]), "newc record")
        key = name[:-1].decode()
        if key == "TRAILER!!!":
            need(nbytes==0 and not any(blob[pos:]), "newc trailer")
            return result
        need(key not in result and nums[12]==0 and (not zero_times or nums[5]==0), "newc entry")
        result[key]=(tuple(nums[:5]+nums[7:11]),blob[start:start+nbytes])


def framed_disks(lab, previous):
    target=lab/"framed"
    manifest=table(target/"inputs.sha256")
    report={}
    for mode,arm in (("old","off"),("v5","A")):
        old=previous[mode]
        original=old["init"][1]
        need(original==(lab/arm/(mode+"-init")).read_bytes(), mode+" original PID 1")
        expected, n=re.subn(rb'(?m)^echo ("?P63[^\n]*)$',rb'echo \1 > /dev/kmsg',original)
        need(n==3 and b"echo KA_GUEST_DONE\n" in expected, "PID 1 redirects")
        item={}
        for label in (mode+"-init",mode+"-list",mode+".cpio"):
            path=target/label
            item[label]=path.read_bytes()
            need(not path.is_symlink() and digest(item[label])==manifest[label], "framed manifest "+label)
        image=item[mode+".cpio"]
        need(digest(image)==FRAMED[mode] and item[mode+"-init"]==expected, mode+" framed init")
        recipe=(lab/arm/(mode+"-list")).read_bytes()
        expected_recipe=recipe.replace(f"/legacy01/{arm}/{mode}-init".encode(),
                                       f"/legacy01/framed/{mode}-init".encode()) + b"nod /dev/kmsg 600 0 0 c 1 11\n"
        need(item[mode+"-list"]==expected_recipe, mode+" framed recipe")
        want={**old,"init":(old["init"][0],expected),
              "dev/kmsg":((728,0o020600,0,0,1,3,1,1,11),b"")}
        new=newc(image,True)
        need(list(new)==list(want) and new==want, mode+" changed payload or metadata")
        report[mode]=dict(sha256=FRAMED[mode],source=arm,original=PRIOR_RAM[arm,mode],
                          pid1=digest(expected),redirects=n,zero_mtime=True,
                          new_character_device="dev/kmsg 0600 1:11",busybox=digest(new["bin/busybox"][1]))
    need(report["old"]["busybox"]==report["v5"]["busybox"],"framed BusyBox mismatch")
    # This disk is an adjacent artifact, not an admissible input to any of the 72 boots.
    if (target/"rt.cpio").is_file():
        need(manifest["rt.cpio"]==digest((target/"rt.cpio").read_bytes())==RT_AUX,"auxiliary RT disk")
        report["rt_auxiliary_only"]=RT_AUX
    return report


def builds(lab):
    """One pass per distinct artifact. Do not rehash a kernel once per guest."""
    need(digest((lab.parent / "busy.cpio").read_bytes()) == BUSY, "busy cpio")
    out = {}
    previous = {}
    for arm, bits in BITS.items():
        d = lab / arm
        files = table(d / "files.sha256")
        disks = table(d / "ramdisks.sha256")
        for file in ("bzImage", ".config", "proj63_typed_reader_fixture.c"):
            need(digest((d / file).read_bytes()) == files[file], arm + " build " + file)
        need(files["proj63_typed_reader_fixture.c"] == V5, arm + " frozen V5 fixture")
        need(files["bzImage"]==KERNEL[arm] and files[".config"]==CONFIG[arm], arm+" pinned build")
        conf = set((d / ".config").read_text().splitlines())
        yes = lambda sym: "CONFIG_" + sym + "=y" in conf
        actual = "".join(str(int(yes("PROJ63_" + k))) for k in OPTS)
        need(actual == bits and all(yes(k) for k in ("SMP", "PROVE_LOCKING", "DEBUG_LOCK_ALLOC"))
             and not any(yes(k) for k in ("PREEMPT_RT", "SCHED_PROXY_EXEC", "PROJ63_READER_GROUP_PI")),
             arm + " PI config")
        maxcpu, = [v.split("=")[1] for v in conf if v.startswith("CONFIG_NR_CPUS=")]
        out[arm] = dict(kernel=files["bzImage"], config=files[".config"], bits=actual,
                        nr_cpus=int(maxcpu), scx_compiled=yes("SCHED_CLASS_EXT"), boot_disks={})
        for mode, entry in [("old", "proj63_rwlock_fixture"), ("v5", "proj63_typed_reader_fixture")]:
            if mode == "old" and arm not in ("off", "on") or mode == "v5" and arm == "off":
                continue
            init = (d / (mode + "-init")).read_bytes()
            ram = (d / (mode + ".cpio")).read_bytes()
            need(digest(init) == disks[mode + "-init"] and digest(ram) == disks[mode + ".cpio"]
                 and ram.count(init) == 1 and init.count(f"echo 1 > /sys/module/{entry}/parameters/run\n".encode()) == 1
                 and b"taskset -p 1 1" in init and b"echo -1 > /proc/sys/kernel/sched_rt_runtime_us" in init,
                 arm + " initrd " + mode)
            need(disks[mode+".cpio"]==PRIOR_RAM[arm,mode],arm+" prior initrd")
            contents=newc(ram)
            need(contents["init"][1]==init and contents==previous.setdefault(mode,contents),
                 "different original initrd payload for "+mode)
            out[arm]["boot_disks"][mode] = disks[mode + ".cpio"]
    need(out["off"]["kernel"] == OFF and len({v["kernel"] for v in out.values()}) == 4,
         "kernel arm distinction")
    return out, framed_disks(lab, previous)


def readone(p):
    names = ["identity.json", "result.json", "monotonic.json", "qmp.jsonl", "serial.log",
             "schedstat.before.json", "schedstat.after.json", "stderr.log"]
    need(not p.is_symlink() and all((p/k).is_file() and not (p/k).is_symlink() for k in names),
         "missing or aliased records")
    files = {n: (p/n).read_bytes() for n in names}
    hashes = {k:digest(v) for k,v in files.items()}
    if p.name == "pair-01-off":
        need(all(hashes[k] == v for k,v in FIRST.items()), "frozen first boot")
    need(not files["stderr.log"].strip(), "QEMU stderr")
    return dict(meta=load(files["identity.json"]), result=load(files["result.json"]),
                mono=load(files["monotonic.json"]), qmp=[load(x) for x in files["qmp.jsonl"].splitlines()],
                before=load(files["schedstat.before.json"]), after=load(files["schedstat.after.json"]),
                serial=files["serial.log"].decode(), hashes=hashes)


def monitor(d, n):
    q = d["qmp"]
    names = ["qmp_capabilities", "query-status", "query-kvm", "query-cpus-fast", "cont", "quit"]
    commands = [r for r in q if "execute" in r]
    replies = {r["id"]: r["return"] for r in q if "return" in r}
    events = [r for r in q if "event" in r]
    need(len(q) == 15 and "QMP" in q[0] and
         [(r["id"],r["execute"]) for r in commands] == list(enumerate(names, 1))
         and set(replies) == set(range(1,7)) and all("error" not in r for r in q),
         "QMP transaction")
    need(replies[2]["status"] == "prelaunch" and replies[2]["running"] is False
         and replies[3] == {"enabled":True, "present":True}, "paused KVM")
    need([r["event"] for r in events] == ["RESUME","SHUTDOWN"]
         and events[1]["data"] == {"guest":False,"reason":"host-qmp-quit"}
         and q.index(commands[4]) < q.index(events[0]) < q.index(commands[5]) < q.index(events[1]),
         "QMP lifecycle")
    cpu = replies[4]
    need(sorted(r["cpu-index"] for r in cpu) == list(range(n)) and all(r["target"]=="x86_64" for r in cpu),
         "vCPU list")
    pins = {str(r["thread-id"]): r["cpu-index"]*2+2 for r in cpu}
    a,b = d["before"], d["after"]
    need(set(a) == set(b) and len(a) == n+1 and len(pins) == n and set(pins)<set(a), "thread list")
    main, = set(a)-set(pins)
    pins[main] = 0
    for tid, pin in pins.items():
        need(all(s[tid]["cpu"] == pin and s[tid]["affinity"] == [pin] for s in (a,b)), "affinity")
        x,y = [list(map(int,s[tid]["schedstat"].split())) for s in (a,b)]
        need(len(x) == len(y) == 3 and x[0] < y[0] and all(i <= j for i,j in zip(x,y)), "schedstat")
    ts = [e["timestamp"]["seconds"]*10**9+e["timestamp"]["microseconds"]*1000 for e in events]
    return ts[1]-ts[0]


def disk(name, original_failure=False):
    mode,round_,arm=name.split("-")
    need(not original_failure or name==BAD_NAME,"unknown excluded attempt")
    if mode=="v5" and not original_failure or mode=="old" and int(round_)>=2:
        return ROOT+"/legacy01/framed/"+mode+".cpio",FRAMED[mode]
    if mode in ("old","v5"):
        return ROOT+"/legacy01/"+arm+"/"+mode+".cpio",PRIOR_RAM[arm,mode]
    return ROOT+"/busy.cpio",BUSY


def identity(name, d, catalog, original_failure=False):
    mode, _, arm = name.split("-")
    n, extra, required = PARAMS[mode]
    root = ROOT + "/legacy01/" + arm
    append = "console=ttyS0,115200 loglevel=7 panic=-1 nokaslr " + extra
    cpio,ram=disk(name, original_failure)
    cmd = [Q+"/bin/qemu-system-x86_64", "-machine", "pc,accel=kvm", "-cpu", "host", "-S", "-smp", str(n),
           "-m", "768M", "-nodefaults", "-no-reboot", "-display", "none", "-nic", "none",
           "-L", Q+"/share/qemu", "-bios", Q+"/share/seabios/bios-256k.bin", "-qmp", "stdio",
           "-serial", "file:serial.log", "-kernel", root+"/bzImage", "-initrd", cpio, "-append", append]
    m,r,s = d["meta"],d["result"],d["mono"]
    for k, v in dict(kernel=catalog[arm]["kernel"], initrd=ram, boot=HOST, qemu=QEMU, bios=BIOS,
                     cpus=n, required=required, timeout=120, cmd=cmd).items():
        need(m[k] == v, "wrong " + k)
    need(m["ok"] is False and r["ok"] is True and r == {**m, "ok":True, "exit":0, "end":r["end"]},
         "failed guest")
    need(s["clock"] == "CLOCK_MONOTONIC" and s["boot"] == HOST and
         all(type(s[k]) is int for k in ("start","end")) and 0 < s["start"] < s["end"], "monotonic")
    qspan = monitor(d, n)
    return append, dict(name=name, kernel=m["kernel"], initrd=ram, cpus=n,
                        start_ns=s["start"], end_ns=s["end"], host_ns=s["end"]-s["start"],
                        realtime_ns=r["end"]-m["start"], qmp_realtime_ns=qspan,
                        serial=d["hashes"]["serial.log"], evidence=digest(json.dumps(d["hashes"],sort_keys=True).encode()))


def fields(line, marker, keys):
    tag, _, payload = line.partition(" ")
    pairs = [x.split("=",1) for x in payload.split()]
    need(tag == marker and all(len(x) == 2 for x in pairs) and
         [x[0] for x in pairs] == keys.split(), "record schema " + marker)
    return {k:int(v) if re.fullmatch(r"-?\d+",v) else v for k,v in pairs}


class Reader:
    def __init__(self, lines):
        self.lines = iter(lines)

    def take(self, literal=None):
        row = next(self.lines, None)
        need(row is not None and (literal is None or literal == row), "row order " + str(literal))
        return row


def event_map(c, rows, base, default_cpu=1):
    ids, events = {}, {}
    for i,e in enumerate(rows):
        role = e["role"]
        key = role + "." + (e.get("name") or e.get("event") or e.get("phase"))
        need(e["case"] == c and key not in events, c + " event identity")
        need(e["tid"] > 0 and ids.setdefault(role,e["tid"]) == e["tid"]
             and e["base"] == base[role] and e["cpu"] == (default_cpu if isinstance(default_cpu,int)
                                                           else default_cpu[role]), c + " holder identity")
        if "readers" in e:
            need((e["readers"],e["writers"]) in ((0,0),(1,0),(2,0),(0,1)), c + " exclusion")
        events[key] = {**e,"pos":i}
    need(len(set(ids.values())) == len(ids), c + " role alias")
    return ids, events


def order(events, keys):
    group = [events[k] for k in keys.split()]
    need(all(a["pos"]<b["pos"] and a.get("ns",0)<=b.get("ns",0) for a,b in zip(group,group[1:])),
         "checkpoint order")


def mutex_case(c, rows, pi):
    ids,e = event_map(c, rows, dict(L=79,H=19,W=39,M=49,L1=79,L2=89))
    if c.startswith("chain"):
        cancel = c == "chain_cancel"
        need(len(e) == (23 if cancel else 20), "chain count")
        need(all(r["lock_id"] == (4 if r["role"]=="L2" or r["name"].endswith("_B")
                                  or r["name"]=="after_B_unlock" else 3) for r in rows), "chain object")
        order(e,"L2.held_B L1.held_A L1.attempt_B L1.blocked_B L2.first_donation H.attempt_A "
                "H.blocked_A L1.chain_wait_B L1.full_chain L2.full_chain L2.before_B_unlock "
                "L2.after_B_unlock L2.post_B_release L1.post_B_release L1.after_B_unlock "
                "L1.before_A_unlock L1.after_A_unlock")
        order(e,"L2.before_B_unlock L1.acquired_B L2.post_B_release")
        for key,actor in {"L1.attempt_B":"L2", "L2.first_donation":"L1", "H.attempt_A":"L1",
                          "L1.full_chain":"H", "L2.full_chain":"L1","L2.post_B_release":"L1"}.items():
            need(e[key]["value"]==ids[actor], "chain donor/owner")
        need(e["L1.blocked_B"]["value"]==e["L1.chain_wait_B"]["value"]==2
             and e["H.blocked_A"]["value"]==(1 if cancel else 2), "chain wait")
        raised = 19 if pi else 89
        single = 79 if pi else 89
        middle = 19 if pi else 79
        if cancel:
            order(e, "L2.full_chain H.signal H.interrupted L1.still_waiting_B L1.after_cancel "
                     "L2.after_cancel L2.before_B_unlock")
            need([e[k]["value"] for k in ("H.signal","H.interrupted","L1.still_waiting_B",
                                           "L1.after_cancel","L2.after_cancel")] ==
                 [10,-4,2,ids["H"],ids["L1"]] and e["L1.after_cancel"]["eff"]==79
                 and e["L2.after_cancel"]["eff"]==single, "chain withdrawal")
        else:
            order(e,"L1.acquired_B H.still_waiting_A L2.post_B_release L1.before_A_unlock H.acquired_A")
            order(e,"L2.after_B_unlock H.still_waiting_A")
        need([e[k]["eff"] for k in ("L2.held_B","L2.first_donation","L1.full_chain","L2.full_chain",
                                     "L2.before_B_unlock","L2.after_B_unlock","L2.post_B_release",
                                     "L1.post_B_release","L1.after_A_unlock")] ==
             [89,single,middle,raised,single if cancel else raised,89,89,79 if cancel else middle,79],
             "chain restoration")
        return
    need(all(r["lock_id"] == 1 for r in rows), "mutex object")
    order(e,"L.attempt L.held L.work_start L.before_unlock L.after_unlock")
    need(e["L.before_unlock"]["value"]==-1029382895 and e["L.held"]["eff"]==e["L.after_unlock"]["eff"]==79,
         "owner or work")
    if c=="uncontended":
        order(e, "L.after_unlock L.try_acquired")
        return
    cancel = c in ("cancel","fatal")
    for waiter in ("WH" if c in ("multiple","cancel") else "H"):
        blocked = "L.after_"+waiter+"_blocked"
        order(e,f"L.held {waiter}.attempt {waiter}.blocked {blocked} L.before_unlock")
        need(e[blocked]["value"] == ids[waiter] and
             e[waiter+".blocked"]["value"]=={"fatal":258,"cancel":1}.get(c,2), "mutex waiter")
        if cancel:
            after = "L.after_"+waiter+"_exit"
            order(e,f"{blocked} {waiter}.signal {waiter}.interrupted {after} L.before_unlock")
            need(e[waiter+".signal"]["value"]==(9 if c=="fatal" else 10)
                 and e[waiter+".interrupted"]["value"]==-4 and waiter+".acquired" not in e
                 and e[after]["value"]==ids[waiter], "mutex cancellation")
        else:
            order(e,"L.before_unlock "+waiter+".acquired")
    need(e["L.after_H_blocked"]["eff"]==(19 if pi else 79) and
         e["L.before_unlock"]["eff"]==(19 if pi and not cancel else 79), "mutex priority")
    if c=="inversion":
        order(e,"H.blocked L.gates_open M.work_start M.work_end")
        order(e,"H.acquired M.work_start" if pi else "M.work_end L.work_start")
        need(e["M.work_end"]["value"]==-1847323903, "interference work")
    if c=="multiple":
        order(e,"H.blocked W.blocked")
        need(e["L.after_W_blocked"]["eff"]==(19 if pi else 79), "top waiter")
    if cancel:
        need(e["L.after_H_exit"]["eff"]==(39 if pi and c=="cancel" else 79), "remaining donor")
    if c=="cancel":
        order(e,"W.blocked H.blocked L.after_H_exit W.signal L.after_W_exit")
        need(e["L.after_W_blocked"]["eff"]==(39 if pi else 79) and e["L.after_W_exit"]["eff"]==79,
             "final donor")


def rwsem_case(c, rows, pi):
    _,e = event_map(c,rows,dict(L=79,H=19,M=39,R1=79,R2=59,W=39 if c=="downgrade" else 19))
    if c in ("writer_reader","writer_writer","cancel","downgrade"):
        high=e["L.with_high"]
        need((high["writers"],high["value"],high["eff"])==(1,1,19 if pi else 79), "rwsem owner")
        order(e,"L.entered H.attempt H.blocked L.with_high")
    if c.startswith("writer"):
        order(e,"L.entered L.try_mask H.blocked L.with_high L.leaving H.entered H.leaving H.released")
        need(e["L.try_mask"]["value"]==0 and e["H.blocked"]["value"]==2 and
             e["H.entered"]["writers"]==int(c=="writer_writer") and e["L.released"]["eff"]==79, "writer handoff")
    if c=="cancel":
        order(e,"L.entered M.attempt M.blocked L.with_mid H.attempt L.with_high H.interrupted "
                "L.after_high_cancel M.interrupted L.after_mid_cancel L.released")
        need([e[k]["value"] for k in ("M.blocked","H.blocked","H.interrupted","M.interrupted")]
             ==[258,1,-4,-4] and "M.entered" not in e and "H.entered" not in e, "rwsem cancel")
        for k,prio in [("L.with_mid",39),("L.after_high_cancel",39),("L.after_mid_cancel",79)]:
            need((e[k]["eff"],e[k]["writers"],e[k]["value"])==(prio if pi else 79,1,1), "rwsem withdrawal")
    if c=="readers":
        order(e,"R1.entered R2.entered W.blocked R1.with_writer R2.with_writer R2.leaving "
                "R1.last_reader R1.leaving W.entered W.released")
        need([(e[k]["readers"],e[k]["eff"]) for k in ("R1.with_writer","R2.with_writer","R1.last_reader")]
             ==[(2,79),(2,59),(1,79)], "rwsem shared holders")
    if c=="downgrade":
        order(e,"L.with_high H.entered L.shared")
        order(e,"L.downgraded W.blocked L.shared H.shared H.leaving L.leaving W.entered")
        need(e["L.downgraded"]["eff"]==79 and e["L.shared"]["readers"]==e["H.shared"]["readers"]==2,
             "rwsem downgrade")
    if c=="nonowner":
        order(e,"R1.entered W.blocked R2.attempt W.entered W.released")
        need("R2.nonowner_put" in e, "nonowner put")
    if c in ("readers","nonowner","downgrade"):
        need(e["W.entered"]["writers"]==1 and e["W.blocked"]["value"]==2, "rwsem exclusion")


def pair(stream, pi):
    stream.take(f"P63 start mode=native rt=0 scx=0 proxy=0 pi_config={pi} chain_protocol=1 cpus=2 "
                "critical_iters=250000 medium_iters=12000000")
    for c in MX:
        stream.take(f"P63 begin case={c} lock_id={3 if c.startswith('chain') else 1}")
        records = []
        while (line:=stream.take())!=f"P63 end case={c} violations=0 in_lock=0":
            records.append(fields(line.removeprefix("P63 "), "event", "case lock_id role tid cpu name ns base eff value"))
        mutex_case(c, records, pi)
    stream.take("P63 complete")
    stream.take(f"P63RW_BEGIN pi={pi}")
    for c in RS:
        records = []
        while (line:=stream.take())!=f"P63RW_END case={c} violations=0":
            records.append(fields(line, "P63RW", "case event role tid cpu base eff readers writers value"))
        rwsem_case(c, records, pi)
    return dict(mutex=len(MX),rwsem=len(RS))


def old(stream, pi):
    stream.take(f"P63TL_BEGIN pi={pi} control=0")
    for c in TL:
        writer = c != "readers_writer"
        if writer:
            stream.take(f"P63TL_PULSE case={c} active={pi} owner_on_cpu={1-pi} done=1 cpu=1 base=9")
        keys = ("L.acquired H.waiting L.with_waiter L.released H.acquired H.released" if writer else
                "R1.acquired R2.acquired W.waiting R1.shared R2.shared R2.released "
                "R1.last R1.released W.acquired W.released")
        seq = [fields(stream.take(),"P63TL","case role phase tid cpu base eff readers writers state evidence")
               for _ in keys.split()]
        _,e = event_map(c, seq, dict(L=79,H=19,W=19,R1=79,R2=59),dict(L=1,H=2,W=3,R1=1,R2=2))
        need(list(e) == keys.split(), "old sequence")
        for row in seq:
            p,role = row["phase"],row["role"]
            occ = row["readers"],row["writers"]
            need(row["eff"]==(19 if p=="with_waiter" and pi else row["base"]), "old boost or release")
            if p=="waiting":
                code = {"writer_reader":767,"writer_writer":511,"readers_writer":1280}[c]
                need((row["state"],row["evidence"])==((2,1) if pi else (0,code))
                     and occ==((0,1) if writer else (2,0)), "old waiter")
            elif p=="acquired":
                writing = role in ("W","L") or (c=="writer_writer" and role=="H")
                need(row["evidence"]==1-pi and occ==((0,1) if writing else (2 if role=="R2" else 1,0)),
                     "old acquired")
            elif p=="released":
                need(row["evidence"]==0, "old release")
            else:
                need(row["evidence"]==1 and occ==((0,1) if writer else (2 if p=="shared" else 1,0)),
                     "old holder")
        stream.take(f"P63TL_END case={c} violations=0")
    for op in OPS:
        bh,irq=int(op.endswith("_bh")),int(op.endswith("_irqsave"))
        stream.take(f"P63TL_NATIVE op={op} held={513 if bh else 1} irq={irq} bh={bh} after=0 restored=1")
    return dict(typed=3,native=6)


def v5(stream, arm):
    slotted = arm=="on"
    stream.take(f"P63TR_START pi={int(arm!='A')} slot_pi={int(slotted)} cpus=6")

    def read(kind, names, ptr=""):
        line=stream.take()
        r=fields(line,"P63TR_"+kind,names)
        for name in ptr.split():
            hit=re.search(rf"\b{name}=([0-9a-f]{{16}})(?: |$)",line)
            need(hit, "V5 pointer "+name)
            r[name]=int(hit[1],16)
        return r

    addresses=set()
    def new(ptr):
        need(ptr>0 and ptr not in addresses,"V5 lock alias")
        addresses.add(ptr)

    obj=read("DISTINCT","legacy new legacy_unchanged uncontended","legacy new")
    need(obj["legacy_unchanged"]==obj["uncontended"]==1,"V5 legacy")
    new(obj["legacy"])
    new(obj["new"])
    last=0
    for n in (2,3):
        slots=[]
        if slotted:
            for i in (0,1):
                s=read("SLOT","n slot reader guard owner depth","guard")
                need((s["n"],s["slot"],s["depth"])==(n,i,1) and s["owner"]==s["reader"]>0,
                     "V5 slot owner")
                new(s["guard"])
                slots.append(s)
        actor={}
        for j in range(n):
            s=read("STAGE","n first left writer backend gate blocked entered ns gate_owner backend_count "
                   "raw_cnts raw_wait_lock","backend gate blocked")
            need((s["n"],s["first"],s["left"],s["entered"])==(n,j,n-j,0) and s["ns"]>last, "V5 stage order")
            last=s["ns"]
            ident=s["writer"],s["backend"],s["gate"]
            if not j:
                target=ident
                need(s["writer"]>0, "V5 writer")
                new(s["backend"])
                if arm!="A" and s["gate"]!=s["backend"]:
                    new(s["gate"])
            need(ident==target, "V5 writer or object drift")
            blocked=slots[j]["guard"] if slotted and j<2 else 0
            witness=(s["gate_owner"],s["backend_count"],s["blocked"],int(s["raw_cnts"],16),s["raw_wait_lock"])
            need(witness==((0,-1,0,(n-j)*512+256,1) if arm=="A" else (s["writer"],n-j,blocked,0,0))
                 and (s["gate"]==0)==(arm=="A"), "V5 wait edge")
            for k in range(n):
                a=read("ACTOR","n first index tid base eff released class")
                boosted=slotted and j==k and k<2
                need((a["n"],a["first"],a["index"],a["base"],a["eff"],a["released"],a["class"])==
                     (n,j,k,120,19 if boosted else 120,int(k<j),3 if boosted else 1), "V5 donation")
                need(actor.setdefault(k,a["tid"])==a["tid"]>0 and a["tid"]!=s["writer"]
                     and (not slotted or k>=2 or slots[k]["reader"]==a["tid"]), "V5 reader identity")
            need(len(set(actor.values()))==n,"V5 duplicate reader")
        for k in range(n):
            stream.take(f"P63TR_READER_DONE n={n} index={k} tid={actor[k]} before=120 after=120 final=120")
        stream.take(f"P63TR_CASE n={n} exclusive=1 drained=1 restored={n} reacquire=1")
    raw=read("RAW","hard_kind soft_kind hard irq_off hard_held hard_irq_held hard_try hard_released "
             "soft soft_try hard_value soft_value hard_lock soft_lock","hard_lock soft_lock")
    new(raw.pop("hard_lock"))
    new(raw.pop("soft_lock"))
    need(raw==dict(hard_kind="raw_spinlock",soft_kind="native_rwlock",hard=1,irq_off=1,hard_held=1,
                   hard_irq_held=1,hard_try=0,hard_released=1,soft=1,soft_try=0,hard_value=67,soft_value=68),
         "V5 raw controls")
    stream.take("P63TR_DONE cases=2 raw=1 legacy=1")
    return dict(v5=1)


def verify(name,d,catalog,original_failure=False):
    mode,_,arm=name.split("-")
    append,report=identity(name,d,catalog,original_failure)
    raw=d["serial"]
    n=report["cpus"]
    need(not FAULT.search(raw) and raw.count("Linux version ")==1 and "Linux version 6.18.0 " in raw
         and "Lock dependency validator:" in raw, "kernel or guest fault")
    lines=[re.sub(r"^\[\s*\d+\.\d+\]\s+","",line).rstrip() for line in raw.splitlines()]
    for s in ["Command line: "+append.rstrip(), "Kernel command line: "+append.rstrip(),
              f"smp: Brought up 1 node, {n} CPUs","Hypervisor detected: KVM","Run /init as init process",
              "clocksource: Switched to clocksource kvm-clock","KA_GUEST_DONE"]:
        need(lines.count(s)==1, "guest banner or completion")
    records=[(i,s) for i,s in enumerate(lines) if "P63" in s]
    at=lines.index("Run /init as init process")
    need(records and records[-1][0] < lines.index("KA_GUEST_DONE") and
         lines.index("Kernel command line: "+append.rstrip()) < records[0][0], "guest boundary")
    stream=Reader([s for i,s in records])
    pi=int(arm=="on")
    if mode in ("v5","old"):
        need(records[0][0]>at, "sysfs trigger before init")
        stream.take(f"P63_GUEST release=6.18.0 online=0-{n-1} rt_runtime_us=-1 rt_period_us=1000000")
        stream.take("P63RUN_TRIGGER_BEGIN")
        cases=v5(stream,arm) if mode=="v5" else old(stream,pi)
        stream.take("P63RUN_TRIGGER_END")
    else:
        need(records[-1][0]<at, "late initcall after init")
        if mode=="pair":
            cases=pair(stream,pi)
        else:
            stream.take(f"P63COMPAT mutex=768 rwsem=384 thread_rwlock=384 rt=0 mpi={pi} spi={pi} tpi={pi} "
                        "gpi=0 prove=1 cpus=4 readers_per_test=2 PASS")
            cases=dict(compat=1)
    need(next(stream.lines,None) is None, "extra marker")
    report["cases"]=cases
    report["path"]=("retries/" if name==BAD_NAME else "boots/")+name
    report["cpio_path"]=d["meta"]["cmd"][-3]
    return report


def chronology(previous, now):
    need(previous["end_ns"] < now["start_ns"], "overlap or wrong plan order")


def mutations(name, data, catalog, good):
    """Each mutation is ephemeral. A wrong rejection does not count."""
    result={}
    def reject(label, rule, fn):
        try:
            fn()
        except ValueError as exc:
            need(rule in str(exc), f"wrong reason for {label}: {exc}")
            result[label]=str(exc)
        else:
            raise ValueError("accepted mutation "+label)

    def badtext(label, pattern, repl, rule):
        d=data.copy()
        d["serial"],n=re.subn(pattern,repl,data["serial"],count=1)
        need(n==1 and data["serial"]!=d["serial"], "mutation target "+label)
        reject(label,rule,lambda:verify(name,d,catalog))

    if name=="pair-01-off":
        for key in ("kernel","initrd","boot","bios","qemu"):
            d=copy.deepcopy(data)
            d["meta"][key]=d["result"][key]="0"*64
            reject("wrong_"+key,"wrong "+key,lambda:verify(name,d,catalog))
        d=copy.deepcopy(data)
        d["mono"]["end"]=d["mono"]["start"]
        reject("zero_duration","monotonic",lambda:verify(name,d,catalog))
        reject("overlap","overlap",lambda:chronology(good,good))
        d=copy.deepcopy(data)
        d["qmp"][6]["return"]["enabled"]=False
        reject("no_kvm","paused KVM",lambda:verify(name,d,catalog))
        d=copy.deepcopy(data)
        next(iter(d["after"].values()))["affinity"]=[99]
        reject("wrong_pin","affinity",lambda:verify(name,d,catalog))
        d=copy.deepcopy(data)
        d["result"]["exit"]=1
        reject("exit","failed guest",lambda:verify(name,d,catalog))
        badtext("wrong_owner",r"(case=chain_cancel lock_id=4 role=L2 tid=)\d+( cpu=1 name=full_chain )",
                r"\g<1>1\g<2>","holder identity")
        badtext("wrong_donor",r"(case=chain_cancel[^\n]*name=after_cancel [^\n]*value=)\d+",
                r"\g<1>1","chain withdrawal")
        badtext("withdrawal_order",r"([^\n]*case=chain_cancel [^\n]*name=signal [^\n]*\n)"
                r"([^\n]*case=chain_cancel [^\n]*name=interrupted [^\n]*\n)",r"\2\1","checkpoint order")
        badtext("remaining_priority",r"(case=cancel event=after_high_cancel[^\n]*eff=)79",
                r"\g<1>19","rwsem withdrawal")
        badtext("rwsem_overlap",r"(case=writer_writer event=entered [^\n]*readers=)0 writers=1",
                r"\g<1>1 writers=1","exclusion")
        badtext("guest_fault","KA_GUEST_DONE","WARNING: problem\nKA_GUEST_DONE","kernel or guest fault")
        badtext("incomplete","KA_GUEST_DONE","", "guest banner")
    if name=="pair-01-on":
        badtext("lost_donation",r"(case=chain_cancel lock_id=4 role=L2 [^\n]*name=full_chain [^\n]*eff=)19",
                r"\g<1>79","chain restoration")
    if name=="old-01-on":
        badtext("old_pulse","writer_reader active=1","writer_reader active=0","row order")
        badtext("old_holder",r"(phase=with_waiter [^\n]*evidence=)1",r"\g<1>0","old holder")
        badtext("old_irq","write_irqsave held=1 irq=1","write_irqsave held=1 irq=0","row order")
    if name=="v5-01-on":
        badtext("slot_owner",r"(P63TR_SLOT n=2 slot=0 [^\n]*owner=)\d+",r"\g<1>0","V5 slot owner")
        badtext("anonymous_entered","first=2 left=1([^\n]*)entered=0","first=2 left=1\\g<1>entered=1","V5 stage")
        badtext("wrong_receiver","eff=19 released=0 class=3","eff=120 released=0 class=1","V5 donation")
    if name=="compat-01-on":
        badtext("wrong_compat","gpi=0 prove=1","gpi=1 prove=1","row order")
    return result


def failed_original(lab, catalog):
    """Require and preserve the real, rejected initial boot. Do not splice console fragments."""
    data=readone(lab/"boots"/BAD_NAME)
    _,receipt=identity(BAD_NAME,data,catalog,True)
    need(receipt["serial"]==BAD_SHA and receipt["evidence"]==
         "48f0c19e576d6588899b840199f5d788b157c076e84aa5de16d22cebee7856f9","rejected original drift")
    try:
        verify(BAD_NAME,data,catalog,True)
    except ValueError as exc:
        need(str(exc)=="row order P63RUN_TRIGGER_BEGIN", "unexpected failure of excluded attempt")
        receipt.update(accepted=False,path="boots/"+BAD_NAME,reason=str(exc),cpio_path=data["meta"]["cmd"][-3])
    else:
        raise ValueError("interleaved V5 attempt was accepted")
    # Even if a record was moved into the retry directory, its disk is ineligible.
    try:
        identity(BAD_NAME,data,catalog)
    except ValueError as exc:
        need(str(exc)=="wrong initrd","unexpected retry rejection")
    else:
        raise ValueError("original boot accepted as retry")
    return receipt


def bootpath(name):
    return ("retries/" if name==BAD_NAME else "boots/")+name


def audit(lab,prefix=72,primary=None):
    labels=plan()
    need(1<=prefix<=len(labels),"prefix out of range")
    full=prefix==len(labels)
    if full:
        for directory,expected in (("boots",set(labels)),("retries",{BAD_NAME})):
            parent=lab/directory
            need(parent.is_dir() and not parent.is_symlink(),"attempt root "+directory)
            actual={p.name for p in parent.iterdir() if p.is_dir()}
            need(actual==expected,f"{directory} missing={sorted(expected-actual)} extra={sorted(actual-expected)}")
    selected=labels[:prefix]
    if prefix==1:
        catalog,frames={"off":dict(kernel=OFF)},{}
    else:
        catalog,frames=builds(lab)
    records=[]
    excluded=[]
    attempts=[]
    rejected={}
    counts=Counter()
    modes=Counter()
    seen=set()

    def track(r):
        if attempts:
            chronology(attempts[-1],r)
        need(r["serial"] not in seen,"duplicated serial")
        seen.add(r["serial"])
        attempts.append(r)

    for name in selected:
        try:
            rel=bootpath(name)
            need(not (lab/rel).parent.is_symlink(),"attempt root link")
            data=readone(lab/rel)
            r=verify(name,data,catalog)
            need(r["path"]==rel,"attempt path")
            if name in EARLY:
                need(r["serial"]==EARLY[name],"original accepted boot changed")
            track(r)
            rejected.update(mutations(name,data,catalog,r))
            counts.update(r["cases"])
            mode,_,arm=name.split("-")
            modes[mode+"-"+arm]+=1
            records.append(r)
            if name=="compat-01-on":
                # Attempt seven occurred after the initial six boots and before the retry.
                bad=failed_original(lab,catalog)
                track(bad)
                excluded.append(bad)
        except (ValueError, KeyError, OSError, TypeError, IndexError) as exc:
            raise ValueError(f"{name}: {exc}") from exc
    need(len(records)==prefix and len(excluded)==int(prefix>=6),"attempt count")
    if full:
        need(counts==dict(mutex=280,rwsem=240,typed=60,native=120,v5=6,compat=6),"case denominators")
        need(modes=={"pair-off":20,"pair-on":20,"old-off":10,"old-on":10,"v5-A":2,"v5-B":2,
                     "v5-on":2,"compat-off":3,"compat-on":3},"arm denominators")
        need(len(attempts)==73 and len(rejected)==25,"attempt or mutation count")
        need(Counter(r["initrd"] for r in records)==Counter({
            BUSY:46, PRIOR_RAM["off","old"]:1, PRIOR_RAM["on","old"]:1,
            FRAMED["old"]:18, FRAMED["v5"]:6}),"accepted disk denominators")
    if primary:
        reported=load(primary.read_bytes())
        need(isinstance(reported,list) and len(reported)==len(records),"primary length")
        for a,b in zip(reported,records):
            need(a["guest"]==b["name"] and all(a[k]==b[k] for k in ["kernel","initrd","serial","cases"]),
                 "primary output disagrees at "+b["name"])
    return dict(scope="legacy functional KVM with explicit transport revision" if full else "prefix only",
                complete=full,checked_boots=len(records),checked_attempts=len(attempts),planned_boots=72,
                mutex_pairs=min(modes["pair-on"],modes["pair-off"]),counts=counts,arms=modes,catalog=catalog,
                framed=frames,accepted_disks=Counter(r["initrd"] for r in records),
                monotonic_clock_host=HOST,
                nonpositive_realtime=[r["path"] for r in attempts if min(r["realtime_ns"],r["qmp_realtime_ns"])<=0],
                primary_compared=bool(primary),rejected=rejected,excluded_attempts=excluded,records=records)


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lab",type=Path,help="path to legacy01")
    selection=cli.add_mutually_exclusive_group()
    selection.add_argument("--prefix",type=int,default=72,help="number of accepted boots in plan order")
    selection.add_argument("--first",action="store_true",help="only boots/pair-01-off")
    cli.add_argument("--primary",type=Path,help="optional JSON array of accepted records")
    opts=cli.parse_args()
    print(json.dumps(audit(opts.lab,1 if opts.first else opts.prefix,opts.primary),indent=2))
