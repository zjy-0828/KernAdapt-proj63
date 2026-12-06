from pathlib import Path
import collections, json, re, sys
out = Path(sys.argv[1])
pairs = int(sys.argv[2])
counts = collections.Counter()
for log in sorted(out.rglob("*.serial.txt")):
    text = log.read_text(errors="replace")
    bits = re.findall(r"\bP63RW_BEGIN pi=(\d+)", text)
    assert len(bits) == 1 and bits[0] in ("0", "1"), log
    pi = int(bits[0])
    assert not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at|INFO: task .*blocked", text), log
    assert collections.Counter(re.findall(r"P63RW_END case=(\w+) violations=(\d+)", text)) == collections.Counter((c, "0") for c in ("writer_reader","writer_writer","cancel","readers","downgrade","nonowner")), log
    by_case = collections.defaultdict(list)
    for serial_line in text.splitlines():
        if "P63RW case=" in serial_line:
            row = dict(re.findall(r"(\w+)=(-?\w+)", serial_line.split("P63RW ",1)[1]))
            by_case[row["case"]].append(row)
    for case, checkpoints in {
        "writer_reader":  [("with_high",19 if pi else 79),("released",79)],
        "writer_writer":  [("with_high",19 if pi else 79),("released",79)],
        "cancel":         [("with_mid",39 if pi else 79),("with_high",19 if pi else 79),("after_high_cancel",39 if pi else 79),("after_mid_cancel",79),("released",79)],
        "downgrade":      [("with_high",19 if pi else 79),("downgraded",79),("shared",79),("released",79)]
    }.items():
        seq = by_case[case]
        def find(role, event):
            matches = [(i,r) for i,r in enumerate(seq) if r["role"] == role and r["event"] == event]
            assert len(matches) == 1, (log, case, role, event)
            return matches[0]
        order = []
        id_l = find("L","entered")[1]["tid"]
        for event, effective in checkpoints:
            idx, entry = find("L",event)
            order.append(idx)
            assert int(entry["eff"]) == effective and entry["base"] == "79" and entry["tid"] == id_l, (log, case, entry)
            if event.startswith("with_") or event.endswith("_cancel"):
                assert entry["writers"] == "1" and entry["readers"] == "0" and entry["value"] == "1", (log, case, entry)
            counts[(pi,case,event,entry["eff"])] += 1
        assert order == sorted(order), (log, case)
        if case.startswith("writer_"):
            blocked_index, blocked = find("H","blocked")
            high_index, high = find("H","entered")
            assert blocked["tid"] != id_l and blocked["tid"] == high["tid"] and blocked_index < order[0] < find("L","leaving")[0] < high_index, (log, case)
        if case == "cancel":
            assert order[1] < find("H","interrupted")[0] < order[2] < find("M","interrupted")[0] < order[3], log
            assert find("H","interrupted")[1]["value"] == find("M","interrupted")[1]["value"] == "-4",log
    readers = {row["role"]:row for row in by_case["readers"] if row["event"] == "with_writer"}
    assert set(readers) == {"R1","R2"} and readers["R1"]["tid"] != readers["R2"]["tid"], log
    for reader, priority in (("R1","79"),("R2","59")):
        row = readers[reader]
        assert row["base"] == row["eff"] == priority and row["readers"] == "2" and row["writers"] == "0", (log,row)
        counts[(pi,"readers",reader,priority)] += 1
    counts[(pi,"boots")] += 1
assert counts[(0,"boots")] == counts[(1,"boots")] == pairs, counts
for key, value in sorted(counts.items()):
    print(",".join(map(str,(*key,value))))
