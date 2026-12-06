#!/usr/bin/env python3
"""Separate audit of who inherited, who still held the lock and when PI unwound."""
import argparse
import csv
from pathlib import Path
import re

CASES = ("forward", "reverse", "swapped", "cancel_both", "cancel_remaining", "capacity", "plain")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def events(text, tag):
    for line in re.findall(r"\b" + tag + r" ([^\r\n]+)", text):
        yield dict(x.split("=",1) for x in line.split())


def inspect(serial, arm):
    text = serial.read_text(errors="replace")
    ids = list(events(text,"P63AR_ID"))
    cancel = list(events(text,"P63AR_CANCEL"))
    obs = list(events(text,"P63AR"))
    done = list(events(text,"P63AR_DONE"))
    result = []
    require(len(obs) == 40 and len(ids) == 21, f"{serial}: record inventory")
    for case in CASES:
        actors = sorted((int(r["role"]),int(r["tid"])) for r in ids if r["case"] == case)
        require([a[0] for a in actors] == [0,1,2] and len({a[1] for a in actors}) == 3, case)
        changes = []
        snapshots = [r for r in obs if r["case"] == case]
        for r in snapshots:
            phase = r["phase"]
            active = [i for i in (0,1) if r[f"r{i}"] == "1"]
            asleep = r["in_call"] == "1"
            if asleep:
                require(int(r["ws"]) in (2,258) and r["wcpu"] == r["wrq"] == "0", phase)
            base = [int(r["b0"]),int(r["b1"])]
            eff = [int(r["e0"]),int(r["e1"])]
            require(base == [89,69] and r["ew"] == r["bw"] == "19", phase)
            who = [i for i in (0,1) if eff[i] != base[i]]
            want = []
            if arm == "on" and case != "plain" and asleep and active:
                first = 1 if case == "swapped" else 0
                want = [first if first in active else active[0]]
            require(who == want and all(eff[i] == 19 for i in who), f"{arm}/{case}/{phase}: {eff}")
            if who:
                require(r["guard" + r["wait_slot"]] == str(who[0]), "actual waiter and guard holder")
            if phase == "overflow_only":
                require(r["read"] == r["x"] == "1" and r["xe"] == r["xb"] == "84" and asleep, phase)
            if phase in ("exclusive","idle"):
                require(not active and r["read"]=="0" and int(r["write"])==int(phase=="exclusive"),phase)
            if phase in ("waiting","one","one_before_cancel","cancelled","retry_waiting"):
                changes.append(f"{phase}:{eff[0]}/{eff[1]}")
        cancelled = [r for r in cancel if r["case"]==case]
        expect_cancel = case.startswith("cancel_")
        require(len(cancelled)==int(expect_cancel) and all(int(r["tid"])==actors[2][1] and r["rc"]=="-4" for r in cancelled),case)
        ending = [r for r in done if r["case"]==case]
        require(len(ending)==3 and all(r["eff"]==r["base"] and r["acquired"]=="1" for r in ending),case)
        require(snapshots[0]["phase"]=="shared" and snapshots[-1]["phase"]=="idle",case)
        result.append((serial.name,arm,case,*(x[1] for x in actors),int(expect_cancel),"/".join(changes)))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("measurement", type=Path)
    p.add_argument("--blocks", type=int, required=True)
    p.add_argument("--csv", type=Path, required=True)
    a = p.parse_args()
    rows = []
    for block in range(1,a.blocks+1):
        for arm in ("native","off","on"):
            rows.extend(inspect(a.measurement/f"{block:02}-{arm}.serial.txt",arm))
    with a.csv.open("x",newline="") as out:
        w=csv.writer(out)
        w.writerow(("serial","arm","scenario","r0_tid","r1_tid","writer_tid","cancelled","phase_R0_R1"))
        w.writerows(rows)
    print(f"{3*a.blocks} boots, {len(rows)} scenarios, {sum(row[-2] for row in rows)} cancellations verified")
