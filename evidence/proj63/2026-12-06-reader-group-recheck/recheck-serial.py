import collections
import re
import sys
from pathlib import Path

CASES = {
    "sequence": {"both": 2, "first": 2, "late_wait": 2, "second": 1,
                 "exclusive": 0, "late_only": 1, "idle": 0},
    "cancel_first": {"both": 2, "first": 2, "late_wait": 2, "reopened": 3,
                     "drained": 0, "retry_exclusive": 0, "idle": 0},
    "cancel_second": {"both": 2, "first": 2, "late_wait": 2, "second": 1,
                      "reopened": 2, "drained": 0, "retry_exclusive": 0, "idle": 0},
}
HEX_FIELDS = {"wb","lb","ad","sem","a0","a1","a2"}
READER_BIAS, WRITER_BIAS = 1 << 31, 1 << 30
BASE = {"R1": 89, "R2": 79, "W": 19, "L": 84}
EXCLUSIVE = {"exclusive", "retry_exclusive"}

def fields(text):
    result = {}
    for part in text.split():
        key, value = part.split("=", 1)
        assert key not in result, text
        result[key] = value
    return result

def value(row, key):
    return int(row[key], 16 if key in HEX_FIELDS else 10)

def matching(row, **expected):
    for key, val in expected.items():
        assert value(row, key) == val, (key, val, row)

def verify(case, records, pi):
    start = records[0][1]
    assert records[0][0] == "P63G_BEGIN" and records[-1][0] == "P63G_END"
    assert records[-1][1]["violations"] == "0"
    matching(start, pi=pi, m=1, r=1, cpu=0)
    tids = {role: value(start, field) for role, field in zip(BASE, ("t1","t2","tw","tl"))}
    ids = set(tids.values()) | {value(start, "ctrl")}
    assert len(ids) == 5 and min(ids) > 0
    snapshots = [row for kind, row in records if kind == "P63G"]
    assert [row["phase"] for row in snapshots] == list(CASES[case])
    for row in snapshots:
        phase = row["phase"]
        count = CASES[case][phase]
        write = phase in EXCLUSIVE
        waiting_writer = phase in ("first", "late_wait", "second")
        expect_e1 = 19 if pi and phase in ("first", "late_wait") else 89
        expect_e2 = 19 if pi and phase == "second" else 79
        matching(row, cpu=0, b1=89, b2=79, bw=19, bl=84,
                 e1=expect_e1, e2=expect_e2, ew=19, el=84,
                 read_cs=count, write_cs=int(write))
        matching(row, adm=tids["W"] if waiting_writer or write else 0,
                 exclusive=tids["W"] if write else 0,
                 registered_w=tids["W"] if write else 0)
        expected_raw = WRITER_BIAS if write else (
            count if waiting_writer and not pi else READER_BIAS + count
        )
        matching(row, raw=expected_raw)
        if waiting_writer:
            blocker = value(start, "a1" if phase == "second" else "a0") if pi else (
                (value(start, "sem") | 3) if case == "sequence" else 0
            )
            matching(row, wb=blocker, ws=2 if case == "sequence" else 258,
                     drain=0 if pi else tids["W"])
            if phase == "second":
                matching(row, g0=0, g1=tids["R2"], s0=0, s1=tids["R2"])
            else:
                matching(row, g0=tids["R1"], g1=tids["R2"],
                         s0=tids["R1"], s1=tids["R2"])
        if phase in ("late_wait", "second", "exclusive"):
            matching(row, lb=value(start,"ad"), ls=2)
        if phase == "idle":
            matching(row, g0=0, g1=0, g2=0, s0=0, s1=0, s2=0)
    actions = {}
    for index, (kind, row) in enumerate(records):
        if kind == "P63G_ACT":
            key = row["role"], row["event"]
            assert key not in actions, row
            matching(row, tid=tids[key[0]], base=BASE[key[0]], cpu=1)
            actions[key] = (index, row)
    for role in ("R1", "R2", "L"):
        matching(actions[role, "released"][1], eff=BASE[role], rc=0)
        matching(actions[role, "recursive"][1], rc=-35)
        matching(actions[role, "double_release"][1], rc=-1)
    for role in BASE:
        matching(actions[role, "done"][1], eff=BASE[role], rc=0)
    assert max(actions[r,"leave"][0] for r in ("R1","R2")) < actions["W","enter"][0]
    if case == "sequence":
        assert actions["W","leave"][0] < actions["L","enter"][0]
    else:
        matching(actions["W","cancel"][1], rc=-4)
        assert actions["L","enter"][0] < actions["W","retry"][0] < actions["W","enter"][0]
    checks = {row["check"]: value(row,"rc") for kind, row in records if kind == "P63G_AUDIT"}
    expected_checks = {"foreign_read_release": -1, "foreign_write_release": -1}
    if case == "cancel_first":
        expected_checks["full"] = -28
    assert checks == expected_checks, checks

def main():
    data = Path(sys.argv[1])
    repeat = int(sys.argv[2])
    counts = collections.Counter()
    for log in sorted(data.glob("*.serial.txt")):
        text = log.read_text(errors="replace")
        assert not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at|soft lockup", text), log
        by_case = collections.defaultdict(list)
        for mark, payload in re.findall(r"\b(P63G(?:_BEGIN|_ACT|_AUDIT|_END)?) (.*?)\s*$", text, re.M):
            row = fields(payload)
            by_case[row["case"]].append((mark, row))
        assert set(by_case) == set(CASES), log
        for case, records in by_case.items():
            pi = value(records[0][1],"pi")
            assert log.name.endswith(("-off.serial.txt","-on.serial.txt")[pi]), log
            try:
                verify(case, records, pi)
            except AssertionError as err:
                raise AssertionError(f"{log}, {case}") from err
            counts[(pi, case)] += 1
    assert counts == {(pi,case): repeat for pi in (0,1) for case in CASES}, counts
    print("pi,case,passes")
    for (pi,case), n in sorted(counts.items()):
        print(f"{pi},{case},{n}")

if __name__ == "__main__":
    main()
