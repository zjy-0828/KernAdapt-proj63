"""Validate each guest's factual lock state and the corresponding API events."""
import re

CASES = ("sequence", "cancel_first", "cancel_second")
ROLES = ("R1", "R2", "W", "L")
BASE = dict(R1=89, R2=79, W=19, L=84)
TID = dict(R1="t1", R2="t2", W="tw", L="tl")
READER_BIAS = 1 << 31
WRITER_BIAS = 1 << 30
MARK = re.compile(r"\b(P63G(?:_BEGIN|_ACT|_END|_AUDIT)?)\s+(.*)$")
TEXT = {"case", "role", "event", "phase", "check"}
HEX = {"ad", "sem", "a0", "a1", "a2", "wb", "lb"}


def decode(serial):
    rows, errors = [], []
    for line_no, line in enumerate(serial.splitlines(), 1):
        if "P63G" not in line:
            continue
        match = MARK.search(line)
        if not match:
            errors.append(f"malformed mark at {line_no}")
            continue
        row = dict(kind=match[1], line=line_no)
        try:
            for pair in match[2].split():
                key, value = pair.split("=", 1)
                if key in row or not key or not value:
                    raise ValueError
                row[key] = value if key in TEXT else int(value, 16 if key in HEX else 10)
            if "case" not in row:
                raise ValueError
        except ValueError:
            errors.append(f"invalid field at {line_no}")
        else:
            rows.append(row)
    return rows, errors


def snapshots(case):
    phases = ["both", "first", "late_wait"]
    if case != "cancel_first":
        phases.append("second")
    if case == "sequence":
        phases.extend(["exclusive", "late_only"])
    else:
        phases.extend(["reopened", "drained", "retry_exclusive"])
    return phases + ["idle"]


def expected(h, arm, case, phase):
    t1, t2, tw, tl = [h[k] for k in ("t1", "t2", "tw", "tl")]
    slots = [0, 0, 0]
    if phase in ("both", "first", "late_wait"):
        slots = [t1, t2, 0]
    elif phase == "second":
        slots = [0, t2, 0]
    elif phase == "reopened":
        slots = [t1, t2, tl] if case == "cancel_first" else [tl, t2, 0]
    elif phase == "late_only":
        slots = [tl, 0, 0]
    n = sum(bool(x) for x in slots)
    waiting = phase in ("first", "late_wait", "second")
    exclusive = phase in ("exclusive", "retry_exclusive")
    late_waits = phase in ("late_wait", "second", "exclusive")
    direct_drain = waiting and arm == "off"
    raw = WRITER_BIAS if exclusive else (0 if direct_drain else READER_BIAS) + n
    wb = 0
    if waiting:
        if arm == "on":
            wb = h["a1"] if phase == "second" else h["a0"]  # mutex tag 0
        elif case == "sequence":
            wb = h["sem"] | 3  # RWSEM_WRITER
    pairs = dict(cpu=0, raw=raw, read_cs=n, write_cs=int(exclusive),
                 drain=tw if exclusive or direct_drain else 0, exclusive=tw if exclusive else 0,
                 registered_w=tw if exclusive else 0, adm=tw if exclusive or waiting else 0,
                 b1=89, b2=79, bw=19, bl=84, ew=19, el=84,
                 e1=19 if arm == "on" and phase in ("first", "late_wait") else 89,
                 e2=19 if arm == "on" and phase == "second" else 79,
                 wb=wb, lb=h["ad"] if late_waits else 0)
    for i, tid in enumerate(slots):
        pairs[f"s{i}"] = pairs[f"g{i}"] = tid
    # Only actors explicitly synchronized in a real lock wait have fixed states.
    if waiting:
        pairs["ws"] = 2 if case == "sequence" else 258
    if late_waits:
        pairs["ls"] = 2
    return pairs


def case_errors(case, arm, rows):
    if (not rows or rows[0]["kind"] != "P63G_BEGIN" or rows[-1]["kind"] != "P63G_END"
        or sum(r["kind"] == "P63G_BEGIN" for r in rows) != 1
        or sum(r["kind"] == "P63G_END" for r in rows) != 1):
        return ["case boundaries"]
    h = rows[0]
    if not all(k in h for k in ("t1", "t2", "tw", "tl", "ctrl", "ad", "sem", "a0", "a1", "a2")):
        return ["incomplete identities"]
    errors = []

    def check(row, want, label):
        for key, value in want.items():
            if row.get(key) != value:
                errors.append(f"{label}/{key}: got {row.get(key)} expected {value}")

    check(h, dict(pi=int(arm == "on"), m=1, r=1, cpu=0), "header")
    ids = [h[k] for k in ("t1", "t2", "tw", "tl", "ctrl")]
    addresses = [h[k] for k in ("ad", "sem", "a0", "a1", "a2")]
    if len(set(ids)) != 5 or min(ids) <= 0 or len(set(addresses)) != 5 or any(x <= 0 or x & 3 for x in addresses):
        errors.append("ambiguous actors or locks")
    check(rows[-1], {"violations": 0}, "end")
    phases = snapshots(case)
    samples = [r for r in rows if r["kind"] == "P63G"]
    if [s.get("phase") for s in samples] != phases:
        errors.append("sample sequence")
    positions = {s.get("phase"): s["line"] for s in samples}
    for s in samples:
        if s.get("phase") in phases:
            check(s, expected(h, arm, case, s["phase"]), s["phase"])
    acts = [r for r in rows if r["kind"] == "P63G_ACT"]
    if any(a.get("role") not in ROLES for a in acts):
        errors.append("unknown actor")
    for role in ROLES:
        expected_events = ["attempt", "recursive", "enter", "leave", "released", "double_release", "done"]
        if role == "W":
            expected_events = ["attempt"] + ([] if case == "sequence" else ["cancel", "retry"])
            expected_events.extend(["enter", "leave", "released", "done"])
        events = [a for a in acts if a.get("role") == role]
        if [a.get("event") for a in events] != expected_events:
            errors.append(f"{role} missing, repeated or out-of-order API event")
        for a in events:
            ev = a.get("event")
            eff = BASE[role]
            if arm == "on" and ev == "leave" and (role == "R1" and case != "cancel_first" or
                                                   role == "R2" and case == "sequence"):
                eff = 19
            rc = {"recursive": -35, "double_release": -1, "cancel": -4}.get(ev, 0)
            key = f"{role}.{ev}"
            check(a, dict(cpu=1, base=BASE[role], eff=eff, tid=h[TID[role]], rc=rc), key)
            positions[key] = a["line"]
    audits = [r for r in rows if r["kind"] == "P63G_AUDIT"]
    checks = ["foreign_read_release"] + (["full"] if case == "cancel_first" else []) + ["foreign_write_release"]
    if [a.get("check") for a in audits] != checks:
        errors.append("audit sequence")
    for a in audits:
        key = a.get("check")
        check(a, dict(cpu=0, tid=h["ctrl"], rc=-28 if key == "full" else -1), key)
        positions[key] = a["line"]

    def ordered(*keys):
        if any(k not in positions for k in keys) or any(positions[a] >= positions[b] for a, b in zip(keys, keys[1:])):
            errors.append("order " + " < ".join(keys))

    ordered("R1.enter", "R2.attempt", "R2.enter", "foreign_read_release", "both",
            "W.attempt", "first", "L.attempt", "late_wait")
    if case != "cancel_first":
        ordered("late_wait", "R1.leave", "R1.double_release", "second")
    if case == "sequence":
        ordered("second", "R2.leave", "W.enter", "foreign_write_release", "exclusive",
                "W.leave", "L.enter", "late_only", "L.leave", "L.double_release", "idle")
        ordered("R2.double_release", "exclusive")
        ordered("W.released", "late_only")
    else:
        prior = "late_wait" if case == "cancel_first" else "second"
        ordered(prior, "W.cancel", "reopened")
        ordered(prior, "L.enter", "reopened")
        if case == "cancel_first":
            ordered("reopened", "full", "R1.leave", "R1.double_release", "R2.leave")
        ordered("reopened", "R2.leave", "R2.double_release", "L.leave", "L.double_release",
                "drained", "W.retry", "W.enter", "foreign_write_release", "retry_exclusive",
                "W.leave", "W.released", "idle")
    ordered("idle", "R1.done", "R2.done", "W.done", "L.done")
    return errors
