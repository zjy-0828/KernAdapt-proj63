# SPDX-License-Identifier: MIT
"""Check a raw serial log from one scoped normal functional execution."""
import argparse
from pathlib import Path
import re
from graph import expect as graph_expect
from sources import verify as source_verify
from audit import validate_bridge, validate_storm

DIAGNOSTICS = re.compile(
    r"\bBUG:|\bWARNING:|Oops:|Kernel panic|Call Trace:|scheduling while atomic|"
    r"sleeping function called|possible recursive locking|possible circular locking|"
    r"inconsistent lock state|held lock freed|bad unlock balance|"
    r"soft lockup|hard lockup|INFO: task .* blocked for more than",
    re.IGNORECASE,
)
PREFIX = re.compile(r"^\[\s*\d+\.\d+\]\s?", re.MULTILINE)
MARKERS = {"CENSUS", "SOURCE", "SOURCE_MATRIX", "GRAPH", "RACE",
           "READER_EXIT", "SCALE", "BRIDGE", "STORM", "RESERVATION",
           "RESERVATION_LAYOUT", "RESERVATION_CANCEL"}
MODES = {
    ("off", 1): {"CENSUS"},
    ("group", 1): {"CENSUS", "SOURCE", "SOURCE_MATRIX"},
    ("group", 8): {"GRAPH"},
    ("group", 9): {"RACE"},
    ("group", 14): {"READER_EXIT"},
    ("scale", None): {"SCALE"},
    ("bridge", None): {"BRIDGE"},
    ("storm", None): {"STORM"},
    ("reservation", None): {"RESERVATION", "RESERVATION_LAYOUT", "RESERVATION_CANCEL"},
}

MARKERS.update(["SOLO","HAND","REKEY","SPIN","STRESS","PROMOTE"])
for kind in ("spin","mixed"):
    for number,name in [(2,"SPIN"),(12,"REKEY"),(13,"PROMOTE")]:
        MODES[kind,number]={name}
MODES["mixed",7]={"STRESS"}
MODES["cost",None]={"SOLO"}
MODES["handoff",None]={"HAND"}

def require(condition, message):
    if not condition:
        raise ValueError(message)

def normalized(raw):
    return PREFIX.sub("", raw)

def selected(lines, prefix):
    return [line for line in lines if line.startswith(prefix + " ")]

def exact_rows(lines, prefix, expected, terminal=None):
    rows = selected(lines, prefix)
    marker = terminal or prefix + " PASS"
    require(rows and rows[-1] == marker, (prefix, "missing final marker"))
    actual = [tuple(map(int, row.split()[1:])) for row in rows[:-1]]
    require(actual == list(expected), (prefix, "record population, order or value mismatch",
                                      len(actual)))
    return len(actual)

def census_plan(group):
    cohorts = [(0, 8, 6)]
    if group:
        cohorts.extend((1, width, 2) for width in (1, 2, 4, 8, 16, 32, 64))
    goals = (120, 98, 49, 98, 49, 120)
    for registered, width, waves in cohorts:
        for wave in range(waves):
            for state in (0, 1, 2, 3 + wave % 2, 5):
                goal = goals[state]
                count = width if goal == 120 or registered else 1
                yield registered, width, wave, state, goal, count, 0

def graph_plan():
    for p in range(6):
        for n, merge in ((1, 0), (2, 0), (4, 0), (8, 0), (16, 0), (3, 0), (5, 1)):
            for step in range(6):
                yield (p, n, merge, step, *graph_expect(p, n, merge, step))

def race_plan():
    # Only the declared protocol order is deterministic, not the winner
    # of the ordinary signal/unlock competition.
    state = 0x63ba2026
    strict = downgrade = must_win = 0
    for i in range(1, 100001):
        state = (state ^ (state << 13)) & 0xffffffff
        state ^= state >> 17
        state = (state ^ (state << 5)) & 0xffffffff
        strict += (state & 3) == 1
        must_win += (state & 3) == 0
        downgrade += bool(state & 4)
        if i % 10000 == 0:
            yield i, strict, must_win, downgrade

def verify_race(lines):
    rows = selected(lines, "RACE")
    plan = list(race_plan())
    require(len(rows) == len(plan) + 1, ("RACE", "population"))
    last = (0, 0)
    for row, (n, strict, must_win, downgrade) in zip(rows[:-1], plan):
        m = re.fullmatch(r"RACE progress=(\d+) ok=(\d+) intr=(\d+)", row)
        require(m is not None, row)
        i, ok, intr = map(int, m.groups())
        require(i == n and ok + intr == n and must_win <= ok <= n - strict
                and ok >= last[0] and intr >= last[1], row)
        last = (ok, intr)
    m = re.fullmatch(r"RACE PASS n=(\d+) ok=(\d+) intr=(\d+) strict=(\d+) downgrade=(\d+)", rows[-1])
    require(m is not None, rows[-1])
    i, ok, intr, strict, downgrade = map(int, m.groups())
    require(i == 100000 and (ok, intr) == last and strict == plan[-1][1]
            and downgrade == plan[-1][3] and ok > 0 and intr > 0, rows[-1])
    return i

def exit_plan():
    for profile, (pa, pb) in enumerate(((49, 79), (79, 49), (49, 49))):
        for step, (mask, actor, peer) in enumerate(
            ((0, 120, 120), (1, pa, pa), (3, min(pa, pb), pa),
             (2, pb, pa), (2, pb, 120), (2, pb, 120), (0, 120, 120))
        ):
            yield profile, step, mask, actor, peer

def scale_plan():
    for groups in (1, 2, 4, 8, 16):
        for readers in (1, 2, 4, 8, 16, 32, 64):
            for writers in (1, 2, 4):
                for cancel, demand_order in ((0, range(writers)), (1, reversed(range(writers)))):
                    for w in demand_order:
                        target = 120 if cancel and not w else 99 - 10 * (w + 1 - cancel)
                        for g in range(groups):
                            yield groups, readers, writers, w, 0, cancel, g, target

def verify_scale(lines):
    rows = selected(lines, "SCALE")
    expected = list(scale_plan())
    require(len(rows) == len(expected) + 1 and rows[-1] == "SCALE PASS",
            ("SCALE", "missing/extra rows or final marker"))
    cells = set()
    for row, want in zip(rows[:-1], expected):
        fields = row.split()
        # SCOPED is the fixture label; it carries no performance ranking.
        require(len(fields) == 12 and fields[1] == "SCOPED", row)
        got = tuple(map(int, fields[2:]))
        require(got[:8] == want and min(got[8:]) >= 0, row)
        cells.add(got[:3])
    require(len(cells) == 105, ("SCALE", "cell count"))
    return len(cells), len(expected)

def verify(raw, fixture, mode=None):
    if fixture == "mixed":
        if mode in (1, 8, 9, 14):
            return verify(raw, "group", mode)
        if mode in (15, 16):
            return verify(raw, "scale" if mode==15 else "reservation")
    key = fixture, mode
    require(key in MODES, ("unknown fixture/mode", key))
    text = normalized(raw)
    lines = text.splitlines()
    require(not DIAGNOSTICS.search(raw), "kernel diagnostic in raw serial")
    require(lines.count("GUEST_DONE") == 1, "missing/duplicate exact GUEST_DONE")
    require(lines.count("reboot: Restarting system") == 1, "missing/duplicate normal reboot")
    terminal = lines.index("GUEST_DONE")
    require(terminal < lines.index("reboot: Restarting system"), "reboot precedes guest completion")
    present = set()
    for i, line in enumerate(lines):
        prefix = line.split(" ", 1)[0]
        if prefix in MARKERS:
            present.add(prefix)
            require(i < terminal, ("test output after GUEST_DONE", prefix))
    require(present == MODES[key], ("unexpected/missing fixture output", present, MODES[key]))

    if fixture in ("spin","mixed"):
        if mode == 2:
            target=[f"SPIN reverse=0 nr={n} match={n} restored=1" for n in (1,2,4,8)]
            target+=["SPIN reverse=1 nr=1 match=1 restored=1","SPIN PASS"]
            require(selected(lines,"SPIN")==target,"spin coverage or restoration")
        if mode == 7:
            require(selected(lines,"STRESS")==[f"STRESS spin={k} operations=100000 PASS" for k in (0,1)],"stress")
        if mode == 12:
            exact_rows(lines,"REKEY",[(k,k%2,1-k%2) for k in range(128)])
        if mode == 13:
            require(selected(lines,"PROMOTE")==["PROMOTE PASS rounds=12000 writes=9000"],"promotion")
        return {"verified":mode}
    if fixture == "cost":
        data=selected(lines,"SOLO")
        require(re.fullmatch(r"SOLO size=\d+ token=\d+ count=8192",data[0]) and data[-1]=="SOLO PASS","cost markers")
        rows=[list(map(int,l.split()[1:])) for l in data[1:-1]]
        require([x[:2] for x in rows]==[[i,j] for i in range(72) for j in range(8)] and
                all(len(x)==3 and x[2]>0 for x in rows),"batch count or interval")
        return {"batches":len(rows)}
    if fixture == "handoff":
        data=selected(lines,"HAND")
        require(data[-1]=="HAND PASS","handoff")
        rows=[list(map(int,l.split()[1:])) for l in data[:-1]]
        require([x[:2] for x in rows]==[[i,j] for i in (0,1) for j in range(272)] and
                all(len(x)==14 and sorted(x[2:5])==[0,1,2] and
                    (not x[0] or x[2:5]==[2,0,1]) for x in rows),"order")
        return {"handoff_rows":len(rows)}

    if fixture in ("off", "group") and mode == 1:
        c = exact_rows(lines, "CENSUS", census_plan(fixture == "group"))
        out = {"census": c}
        if fixture == "group":
            require(lines.index("CENSUS PASS") < next(i for i, line in enumerate(lines)
                    if line.startswith(("SOURCE ", "SOURCE_MATRIX "))), "invalid mode1 order")
            old, matrix = source_verify(text)
            out.update(source=old, source_matrix=matrix)
        return out
    if key == ("group", 8):
        return {"graph_snapshots": exact_rows(lines, "GRAPH", graph_plan()),
                "nodes": sum(len(row) - 4 for row in graph_plan())}
    if key == ("group", 9):
        return {"race_rounds": verify_race(lines)}
    if key == ("group", 14):
        return {"reader_exit_snapshots": exact_rows(lines, "READER_EXIT", exit_plan())}
    if fixture == "scale":
        cells, count = verify_scale(lines)
        return {"scale_cells": cells, "scale_records": count}
    if fixture == "bridge":
        rows = validate_bridge(text, "SCOPED", 0)
        return {"bridge_records": sum(row[3] for row in rows),
                "bridge_dips": sum(row[4] for row in rows)}
    if fixture == "storm":
        rounds, dips = validate_storm(text, "SCOPED")
        return {"storm_rounds": rounds, "storm_dips": dips}
    if fixture == "reservation":
        from reservation import verify_reservation
        return verify_reservation(text)
    raise AssertionError(key)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", choices=("off", "group", "scale", "bridge", "storm", "reservation", "mixed", "spin", "cost", "handoff"))
    parser.add_argument("serial", type=Path)
    parser.add_argument("--mode", type=int)
    args = parser.parse_args()
    outcome = verify(args.serial.read_text(errors="replace"), args.fixture, args.mode)
    print("PASS", args.fixture, args.mode, outcome)

if __name__ == "__main__":
    main()
