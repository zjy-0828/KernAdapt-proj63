#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""KernAdapt #08/#17. AI 辅助。Offline SC checks and optional KA_LATE replay."""
import argparse
from collections import deque
import json
from pathlib import Path
import re
import sys

MODELS = Path(__file__).resolve().parents[1] / "integration/models"
sys.path.insert(0, str(MODELS))
import reader_slot_model as old

VISITS = 2
LATE = "published-after-final-visit"


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def initial(readers):
    # Both F and the candidate keep the open-gate prefilter. All reads counted.
    return old.State((("pre", 0),) * readers, publishes=(0,) * readers)


def steps(s, mode):
    # Reuse the frozen reader automata. Only V5 goes straight from claim to
    # publish. Other modes run the existing under-guard check after claim.
    drained = all(p == "done" for p, _ in s.pc)
    if drained and s.step < VISITS and old.W not in s.guard:
        # rwbase_take_empty or the per-visit count==0 early exit.
        yield "W:enter-empty", s._replace(step=VISITS + 1)
        return
    for label, t in old.actions(s, mode, VISITS):
        if mode == "wrong-owner" and ":publish" in label:
            slot = int(label[-1])
            t = t._replace(guard=old.put(t.guard, slot, (t.task[slot] + 1) % 3))
            label += "-wrong-owner"
        yield label, t


def explore(mode, expected=None):
    start = initial(3)
    pred, todo, reached = {start: None}, deque([start]), set()
    edges = 0
    while todo:
        s = todo.popleft()
        issue = old.violation(s, VISITS)
        if issue:
            trace = []
            while pred[s] is not None:
                s, label = pred[s]
                trace.append(label)
            require(expected == issue, (mode, issue, trace[::-1]))
            return dict(rejected=issue, shortest=trace[::-1],
                        discovered_before_stop=len(pred), edges_before_stop=edges)
        if 0 <= s.step < VISITS and s.guard[s.step] in range(3):
            reached.add("writer-blocked")
        if s.step == VISITS and [p for p, _ in s.pc if p != "done"] == ["anon"]:
            reached.add("anonymous-last")
        outgoing = 0
        for label, t in steps(s, mode):
            edges += 1
            outgoing += 1
            if label.endswith("open?False"):
                reached.add("closed-prefilter")
            if "closed-drop" in label:
                reached.add("closed-under-guard")
            if label.endswith("slots-busy"):
                reached.add("overflow")
            if ":publish" in label:
                reached.add("guarded-after-close" if s.step >= 0 else "publish-open")
                if sum(t.publishes) > 2:
                    reached.add("reuse")
            if label.startswith("W:enter"):
                reached.add(label)
            if t not in pred:
                pred[t] = s, label
                todo.append(t)
        if not outgoing:
            require(s.step > VISITS and s.guard == s.task == (old.FREE, old.FREE),
                    ("dead end or residue", s))
    wanted = {"closed-prefilter", "closed-under-guard", "writer-blocked",
              "anonymous-last", "overflow", "publish-open", "guarded-after-close",
              "reuse", "W:enter", "W:enter-empty"}
    require(not expected and not wanted - reached, (mode, expected, wanted - reached))
    return dict(states=len(pred), transitions=edges, reached=sorted(reached))


def fixture(candidate, site):
    """Project the single-reader barrier schedule in late.c onto the same graph."""
    mode = "recheck" if candidate else "V5"
    close = ["W:close"]
    scan = ["W:lock0", "W:unlock0", "W:lock1", "W:unlock1"]
    pre = ["R0:open?True"]
    claim = ["R0:claim0"]
    commit = ["R0:open"] if candidate else []
    publish = ["R0:publish0"]
    if site == 1:
        path = close + scan + ["R0:open?False"]
    elif site in (2, 3):
        path = pre + close + scan + claim + (["R0:closed-drop0"] if candidate else publish)
    elif site == 4:
        path = pre + claim + commit + close + publish
    else:
        path = pre + claim + commit + publish + close
    s = initial(1)
    for event in path:
        s = dict(steps(s, mode))[event]
    issue = old.violation(s, VISITS)
    if issue:
        require(issue == LATE, issue)
        kind = "late"
    elif s.task[0] == old.FREE:
        require(s.pc[0][0] == "anon" and s.guard[0] == old.FREE, s)
        kind = "anon"
    else:
        require(s.step == 0 and s.guard[0] == s.task[0] == 0, s)
        kind = "pi"
    # The count must still block the writer, including for the observed defect.
    require(not any(e.startswith("W:enter") for e, _ in steps(s, mode)), s)
    return dict(kind=kind, at_sample=path)


def compare(path, predictions):
    rows = [line.split("KA_LATE ", 1)[1].strip() for line in
            path.read_text(errors="replace").splitlines() if "KA_LATE " in line]
    require(len(rows) == 12, (path, "expected start, five trace/summary pairs, end"))
    m = re.fullmatch(r"start candidate=([01]) cpus=([46]) sem=([0-9a-f]+) "
                     r"guard=([0-9a-f]+) reader=(\d+) writer=(\d+)", rows[0])
    require(m, (path, rows[0]))
    candidate, cpus, sem, guard, reader, writer = m.groups()
    require(0 < int(sem, 16) != int(guard, 16) > 0 and 0 < int(reader) != int(writer) > 0,
            (path, "object or PID"))
    arm = "candidate" if int(candidate) else "F"
    require(rows[-1] == "END candidate=" + candidate, (path, rows[-1]))
    for site, predicted in enumerate(predictions[arm], 1):
        trace, counts = rows[2*site-1:2*site+1]
        kind = predicted["kind"]
        owner = 0 if kind == "anon" else int(reader)
        prio = 19 if kind == "pi" else 120  # FIFO-80 writer, ordinary kthread
        require(trace == f"trace site={site} generation=1 count=1 owner={owner} "
                         f"prio={prio} base=120 writer_prio=19 entered=0", (path, trace))
        late, anon, pi = (1000 * (kind == x) for x in ("late", "anon", "pi"))
        require(counts == f"site={site} n=1000 late={late} anon={anon} pi={pi} restored=1000",
                (path, counts))
    return arm, int(cpus)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", type=Path, nargs="+", help="one or more KA_LATE serial.log files")
    args = parser.parse_args()
    frozen = json.loads((MODELS / "results.json").read_text())
    baseline = explore("V5", LATE)
    require(baseline["shortest"] == frozen["V5"]["shortest"], "F trace drift")
    negatives = {name: explore(name, what) for name, what in (
        ("unlock-first", "missing-guard"), ("unguarded", "missing-guard"),
        ("wrong-owner", "missing-guard"), ("twice", "multiple-publications"),
        ("early-entry", "entered-with-reference"))}
    predictions = {arm: [fixture(arm == "candidate", site) for site in range(1, 6)]
                   for arm in ("F", "candidate")}
    checked = [compare(path, predictions) for path in args.serial or []]
    require(len(set(checked)) == len(checked), "duplicate arm and vCPU count")
    matrix = {(arm, n) for arm in predictions for n in (4, 6)}
    print(json.dumps(dict(offline=dict(F=baseline, candidate=explore("recheck"),
                                       synthetic=negatives, predictions=predictions),
                          serial_matches=sorted(checked), missing=sorted(matrix - set(checked))),
                     indent=2))


if __name__ == "__main__":
    main()
