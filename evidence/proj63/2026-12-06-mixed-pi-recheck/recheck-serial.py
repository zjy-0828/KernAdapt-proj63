import collections
import re
import sys
from pathlib import Path

CASES = ("mutex_rwsem", "rwsem_mutex", "cancel")
MODES = ("00", "01", "10", "11")
BASE = (59, 89)
# Pairs are L1/L2 effective priorities at middle, chain, and transfer.
FORWARD = {
    "00": (BASE, BASE, BASE),
    "01": ((59, 59), (59, 59), BASE),
    "10": (BASE, (19, 89), (19, 89)),
    "11": ((59, 59), (19, 19), (19, 89)),
}
HEX_FIELDS = {"d1", "d2", "bl1", "blh"}

def read_rows(serial):
    rows = collections.defaultdict(list)
    for line in serial.splitlines():
        match = re.search(r"\b(P63M(?:_BEGIN|_ACT|_END)?)\s+(.*)", line)
        if match:
            mark, payload = match.groups()
            fields = {}
            for field in payload.split():
                key, value = field.split("=", 1)
                assert key not in fields, line
                fields[key] = value
            rows[fields["case"]].append((mark, fields))
    return rows

def number(row, key):
    return int(row[key], 16 if key in HEX_FIELDS else 10)

def verify_case(case, rows, mode):
    assert [mark for mark, _ in rows].count("P63M_BEGIN") == 1
    assert [mark for mark, _ in rows].count("P63M_END") == 1
    header = rows[0][1]
    assert rows[0][0] == "P63M_BEGIN" and rows[-1][0] == "P63M_END"
    assert header["m"] + header["r"] == mode
    t1, t2, th = (number(header, key) for key in ("t1", "t2", "th"))
    d1, d2 = (number(header, key) for key in ("d1", "d2"))
    assert min(t1, t2, th, d1, d2) > 0 and len({t1, t2, th}) == 3 and d1 != d2
    assert d1 % 4 == d2 % 4 == 0
    opposite = case == "rwsem_mutex"
    middle, chain, handoff = FORWARD[mode[::-1] if opposite else mode]
    expected = {"base": BASE, "middle": middle, "chain": chain}
    if case == "cancel":
        expected["cancelled"] = middle
        handoff = BASE
    expected.update(transfer=handoff, outer_only=handoff, released=BASE, idle=BASE)
    snapshots = [row for mark, row in rows if mark == "P63M"]
    assert [row["phase"] for row in snapshots] == list(expected), snapshots
    for row in snapshots:
        phase = row["phase"]
        assert (number(row, "e1"), number(row, "e2")) == expected[phase], row
        assert tuple(number(row, k) for k in ("b1", "b2", "bh")) == (59, 89, 19), row
        if phase in ("base", "middle", "chain", "cancelled"):
            assert (number(row, "o1"), number(row, "o2")) == (t1, t2), row
        if phase == "transfer":
            assert (number(row, "o1"), number(row, "o2")) == (t1, t1), row
        if phase in ("idle", "outer_only", "released"):
            assert number(row, "o2") == 0, row
        if phase in ("middle", "chain", "cancelled"):
            assert number(row, "bl1") == (d2 if opposite else d2 | 3), row
        if phase == "chain":
            assert number(row, "blh") == ((d1 | 2) if opposite else d1), row
        if phase == "cancelled":
            assert number(row, "blh") == 0, row
    assert rows[-1][1].get("violations") == "0", rows[-1]
    actions = {}
    for mark, event in rows:
        if mark == "P63M_ACT":
            key = event["role"], event["event"]
            assert key not in actions, event
            actions[key] = event
    checks = {
        ("L2", "drop_d2"): (t2, 89, 0),
        ("L1", "drop_d2"): (t1, handoff[0], 0),
        ("L1", "drop_d1"): (t1, 59, 0),
        ("L2", "done"): (t2, 89, 0),
        ("L1", "done"): (t1, 59, 0),
        ("H", "done"): (th, 19, 0),
    }
    if case == "cancel":
        checks["H", "cancel_eintr"] = th, 19, -4
        assert ("H", "enter_d1") not in actions
    else:
        checks["H", "enter_d1"] = th, 19, 0
        checks["H", "drop_d1"] = th, 19, 0
    for key, values in checks.items():
        row = actions[key]
        assert tuple(number(row, k) for k in ("tid", "eff", "rc")) == values, row
    order = [("L2", "enter_d2"), ("L1", "enter_d1"), ("L1", "wait_d2"), ("H", "wait_d1")]
    if case == "cancel":
        order.append(("H", "cancel_eintr"))
    # Each new owner enters after unlock begins. It may run before
    # the previous owner has logged the return from unlock.
    order += [("L2", "leave_d2"), ("L1", "enter_d2"), ("L1", "drop_d2"), ("L1", "leave_d1")]
    if case != "cancel":
        order += [("H", "enter_d1"), ("H", "drop_d1")]
    seqs = [number(actions[key], "seq") for key in order]
    assert seqs == sorted(set(seqs)), seqs
    return middle, chain, handoff

def main():
    root = Path(sys.argv[1])
    repeats = int(sys.argv[2])
    counts = collections.Counter()
    transitions = collections.Counter()
    for log in sorted(root.glob("*.serial.txt")):
        serial = log.read_text(errors="replace")
        assert not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at|soft lockup", serial), log
        rows = read_rows(serial)
        assert set(rows) == set(CASES), log
        for case in CASES:
            header = rows[case][0][1]
            mode = header["m"] + header["r"]
            assert log.name.endswith(f"-{mode}.serial.txt"), log
            try:
                stages = verify_case(case, rows[case], mode)
            except AssertionError as err:
                raise AssertionError(f"{log}, {case}") from err
            counts[(mode, case)] += 1
            transitions[(mode, case, *stages)] += 1
    assert counts == {(mode, case): repeats for mode in MODES for case in CASES}, counts
    print("mode,case,after_L1_wait,after_H_wait,after_inner_transfer,repeat")
    for (mode, case, middle, chain, handoff), repeat in sorted(transitions.items()):
        formatted = [f"{first}/{second}" for first, second in (middle, chain, handoff)]
        print(",".join((mode, case, *formatted, str(repeat))))

if __name__ == "__main__":
    main()
