#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""KernAdapt #12. AI-assisted verifier for the raw UDF guest serial stream."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

ARMS = {
    # UDF_CRED_RWLOCK, RWLOCK_PI, RWLOCK_READER_PI
    "native": (False, True, True),
    "spin": (True, False, False),
    "writer": (True, True, False),
    "reader": (True, True, True),
}
FIELDS = {
    "BOOT": "id dev ro",
    "STAT": "arm k gate count g0 g1 outer reads writes clean",
    "PAIR": "i f d",
    "REJECT": "errno",
    "START": "m",
    "USER": "m tids",
    "LOOK": "m r ino tuple",
    "ACT": "m k r tid cpu wr base p final blocked pc ts",
    "EDGE": "m k n kind target waiter owner top gate count slot slots p drop ns",
    "END": "m k inside fault clean",
    "BURST": "file dir mounts",
    "PASS": "id unmounts",
}
BAD = re.compile(
    r"WARNING:|BUG:|Oops:|Kernel panic|Call Trace:|FAIL|possible circular locking|"
    r"bad unlock balance|inconsistent lock state|INFO: task .* blocked|scheduling while atomic|"
    r"sleeping function called from invalid context|watchdog:.*lockup|"
    r"turning off the locking correctness validator|rcu:.*stall|KA12_(BAD|CTL_ERROR)"
)
BASE = (89, 79, 19)
A = ("111,222,644", "111,222,755")
B = ("333,444,640", "333,444,750")
ID = re.compile(r"[A-Za-z0-9._-]{1,96}")


def require(ok, context):
    if not ok:
        raise ValueError(str(context))


def ints(value, n):
    v = value.split(",")
    require(len(v) == n and all(re.fullmatch(r"-?\d+", x) for x in v), value)
    return tuple(map(int, v))


def address(value):
    require(re.fullmatch(r"[0-9a-fA-F]{16}", value), "address " + value)
    return int(value, 16)


def verify_config(file, arm):
    c = {}
    for line in file.read_text().splitlines():
        m = re.fullmatch(r"CONFIG_(\w+)=(y|n|m)|# CONFIG_(\w+) is not set", line)
        if m:
            name = m[1] or m[3]
            require(name not in c, "duplicate config " + name)
            c[name] = m[2] or "n"
    common = ("X86_64 SMP MULTIUSER BLOCK BLK_DEV UDF_FS PCI VIRTIO_MENU VIRTIO_PCI VIRTIO_BLK "
              "PROC_FS DEVTMPFS BINFMT_ELF PRINTK FUTEX RT_MUTEXES QUEUED_RWLOCKS "
              "PREEMPT_COUNT PROJ63_MUTEX_PI PROJ63_RWSEM_PI PROJ63_RWSEM_READER_PI")
    expected = dict.fromkeys(common.split(), "y")
    expected["PREEMPT_RT"] = "n"
    for flag, enabled in zip(("UDF_CRED_RWLOCK", "RWLOCK_PI", "RWLOCK_READER_PI"), ARMS[arm]):
        expected["PROJ63_" + flag] = "y" if enabled else "n"
    for name, value in expected.items():
        require(c.get(name, "n") == value, (file, name, c.get(name), value))


def records(raw):
    bad = BAD.search(raw)
    require(not bad, bad.group() if bad else "")
    rows = defaultdict(list)
    stream = []
    done = 0
    for line in raw.splitlines():
        if line.strip() == "KA_GUEST_DONE":
            done += 1
            continue
        marker = re.search(r"\bKA12_([A-Z_]+)\b|\bKA_UDF_(PASS)\b", line)
        if not marker:
            continue
        name = marker[1] or marker[2]
        require(done == 0 and name in FIELDS, line)
        parts = line[marker.end():].split()
        fields = FIELDS[name].split()
        require([v.partition("=")[0] for v in parts] == fields, line)
        row = {v.partition("=")[0]: v.partition("=")[2] for v in parts}
        require(all(row.values()), line)
        rows[name].append(row)
        stream.append(name)
    require(done == 1 and raw.count("KA_GUEST_DONE") == 1, "guest termination")
    expected = {"BOOT": 1, "STAT": 10, "PAIR": 7, "REJECT": 1, "START": 4,
                "USER": 4, "LOOK": 3, "ACT": 9, "EDGE": 5, "END": 4,
                "BURST": 1, "PASS": 1}
    require(Counter(stream) == expected, Counter(stream))
    require(stream[0] == "BOOT" and stream[-1] == "PASS", "incomplete stream")
    return rows


def stats(rows, arm):
    sleeping = arm in ("writer", "reader")
    for n, s in enumerate(rows):
        require(s["arm"] == arm and s["clean"] == "1", s)
        k, gate, count, g0, g1, outer = (address(s[a]) for a in
                                       ("k", "gate", "count", "g0", "g1", "outer"))
        require(k and gate and outer and outer not in (k, gate, count, g0, g1), s)
        require(bool(count) == sleeping, s)
        if sleeping:
            require(gate != count and gate != k, s)
        else:
            require(gate == k, s)
        if arm == "reader":
            require(g0 and g1 and len({gate, count, g0, g1}) == 4, s)
        else:
            require(g0 == g1 == 0, s)
        if n in (0, 8):
            require(int(s["reads"]) >= 1 and int(s["writes"]) == 0, s)
            continue
        prev = rows[n-1]
        require(all(s[a] == prev[a] for a in ("k", "gate", "count", "g0", "g1", "outer")), s)
        delta = tuple(int(s[x]) - int(prev[x]) for x in ("reads", "writes"))
        want = {1: (2, 0), 2: (4, 1), 3: (1, 1), 4: (4, 1),
                5: (2, 2), 6: (2, 2), 7: (496, 32), 9: (2, 0)}
        require(delta == want[n], ("counter delta", n, delta, want[n]))


def verify_mode(rows, arm, mode):
    def selected(name):
        return [r for r in rows[name] if int(r["m"]) == mode]

    stat = rows["STAT"][0]
    sleeping = arm in ("writer", "reader")
    actors = selected("ACT")
    edges = selected("EDGE")
    ids = ints(rows["USER"][mode-1]["tids"], 3)
    roles = [0, 1, 2] if mode == 2 else [0, 2]
    require([int(a["r"]) for a in actors] == roles, actors)
    require(len(set(ids)) == 3 and all(ids[r] > 1 for r in roles), ids)
    require(mode == 2 or ids[1] == 0, ids)
    require(len(edges) == len(roles) - 1, edges)
    end = rows["END"][mode-1]
    require((end["inside"], end["fault"], end["clean"]) == ("0", "0", "1"), end)
    require(all(x["k"] == stat["k"] for x in [*actors, *edges, end]), "object drift")
    ts = {}
    for x in actors:
        r = int(x["r"])
        write = int((mode == 2 and r == 2) or mode in (3, 4) or (mode == 1 and r == 0))
        require((int(x["tid"]), int(x["cpu"]), int(x["wr"])) == (ids[r], r+1, write), x)
        require(int(x["base"]) == int(x["final"]) == BASE[r] and x["blocked"] == "0", x)
        held = 0 if sleeping else 1
        require(ints(x["pc"], 4) == (0, held, held, 0), x)
        boost = (mode == 4 or (sleeping and mode in (1, 3)) or
                 (mode == 2 and arm == "reader")) and r != 2
        last = BASE[2] if mode == 4 and r == 0 else BASE[r]
        require(ints(x["p"], 4) == (BASE[r], BASE[r], BASE[2] if boost else BASE[r], last), x)
        ts[r] = ints(x["ts"], 4)
        require(0 < ts[r][0] <= ts[r][1] <= ts[r][2] <= ts[r][3], x)
        require(ts[r][2] - ts[r][1] < 2_000_000_000, x)
    active = set(roles[:-1])
    previous = None
    for n, x in enumerate(edges):
        drop, ns = int(x["drop"]), int(x["ns"])
        require(int(x["n"]) == n and drop in active and int(x["waiter"]) == ids[2], x)
        require(all(ts[i][1] <= ns <= ts[i][2] for i in active), x)
        if previous is not None:
            require(ts[previous][3] <= ns, x)
        if mode == 4:
            require(ns <= ts[0][2] <= ts[0][3] <= ts[2][0], x)
        else:
            require(all(ts[i][1] <= ts[2][0] for i in active), x)
            require(ts[2][0] <= ns <= ts[drop][2] <= ts[2][1], x)
        slots = (0, 0)
        slot = -1
        owner = top = gate = 0
        priority = [BASE[0], BASE[1] if mode == 2 else -1, BASE[2]]
        target = "gate"
        if mode == 4 or (sleeping and mode in (1, 3)):
            kind = "umount" if mode == 4 else "gate"
            target = "outer" if mode == 4 else "gate"
            count = 1 << 30
            owner = gate = ids[0]
            top = ids[2]
            priority[0] = BASE[2]
        elif not sleeping:
            kind = "qrw"
            count = {1: 0xff + 512, 2: 0x100 + 512 * len(active), 3: 0x1ff}[mode]
        elif arm == "writer":
            kind, target, count, gate = "count", "count", len(active), ids[2]
        else:
            kind, target, count = "guard", "g" + str(drop), len(active)
            gate = top = ids[2]
            owner = ids[drop]
            slot = drop
            slots = tuple(ids[r] if r in active else 0 for r in (0, 1))
            priority[drop] = BASE[2]
        require(x["kind"] == kind and x["target"] == stat[target], x)
        require(tuple(int(x[key]) for key in ("owner", "top", "gate", "count", "slot"))
                == (owner, top, gate, count, slot), x)
        require(ints(x["slots"], 2) == slots and ints(x["p"], 3) == tuple(priority), x)
        active.remove(drop)
        previous = drop

def verify(path, arm, expected=None):
    raw = path.read_text(encoding="utf-8", errors="strict")
    rows = records(raw)
    boot_id = rows["BOOT"][0]["id"]
    require(ID.fullmatch(boot_id) and (expected is None or boot_id == expected), boot_id)
    cmd = re.findall(r"Kernel command line:\s*([^\r\n]+)", raw)
    require(len(cmd) == 1 and len(re.findall(r"Linux version 6\.18\.", raw)) == 1,
            "expected one Linux 6.18 boot")
    opts = cmd[0].split()
    require([v for v in opts if v.startswith("ka_udf_id=")] == ["ka_udf_id=" + boot_id],
            "kernel boot id")
    require([v for v in opts if v.startswith("udf.ka_diag=")] == ["udf.ka_diag=1"],
            "kernel diagnostic flag")
    require(rows["BOOT"][0] == dict(id=boot_id, dev="/dev/vda", ro="1"), "disc")
    require(rows["PASS"][0] == dict(id=boot_id, unmounts="2"), "finish")
    require(rows["REJECT"] == [dict(errno="22")], "invalid remount")
    require([(int(r["i"]), r["f"], r["d"]) for r in rows["PAIR"]] ==
            [(1, *A), (2, *B), (3, *B), (6, *B), (7, *A), (8, *A), (1, *B)], rows["PAIR"])
    require([(int(x["m"]), int(x["r"]), x["tuple"]) for x in rows["LOOK"]] ==
            [(1, 2, A[0]), (2, 0, A[0]), (2, 1, A[1])], rows["LOOK"])
    inos = [int(x["ino"]) for x in rows["LOOK"]]
    require(min(inos) > 0 and len(set(inos)) == 3, inos)
    burst = rows["BURST"][0]
    require(burst["mounts"] == "32", burst)
    for kind in ("file", "dir"):
        v = ints(burst[kind], 2)
        require(min(v) >= 0 and sum(v) == 248, v)
    stats(rows["STAT"], arm)
    for key in ("START", "USER", "END"):
        require([int(x["m"]) for x in rows[key]] == [1, 2, 3, 4], rows[key])
    for mode in range(1, 5):
        verify_mode(rows, arm, mode)
    return {"id": boot_id, "arm": arm, "file": str(path), "object": rows["STAT"][0]["k"],
            "edges": [e["kind"] for e in rows["EDGE"]], "burst": burst}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", required=True, choices=tuple(ARMS))
    parser.add_argument("--config", type=Path, help="effective kernel .config")
    parser.add_argument("--id", help="expected ka_udf_id for one boot")
    parser.add_argument("--boots", type=int, help="exact serial count for this group")
    parser.add_argument("serial", nargs="+", type=Path)
    args = parser.parse_args()
    if args.id and len(args.serial) != 1:
        parser.error("--id requires one serial")
    if args.boots is not None and len(args.serial) != args.boots:
        parser.error("unexpected boot count")
    if args.config:
        verify_config(args.config, args.arm)
    seen = set()
    for file in args.serial:
        try:
            result = verify(file, args.arm, args.id)
            require(result["id"] not in seen, "repeated boot " + result["id"])
        except (ValueError, KeyError, OSError) as err:
            raise ValueError(f"{file}: {err}") from err
        seen.add(result["id"])
        print(json.dumps(result, sort_keys=True))
    print(json.dumps({"ok": True, "arm": args.arm, "serials": len(seen),
                      "config": str(args.config) if args.config else None}, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        sys.exit(f"UDF verification failed: {error}")
