import collections
import re
import sys
from pathlib import Path

CASES = {"writer_reader", "writer_writer", "readers_writer"}
NATIVE_OPERATIONS = {
    "read": (0, 0),
    "write": (0, 0),
    "read_irqsave": (1, 0),
    "write_irqsave": (1, 0),
    "read_bh": (0, 1),
    "write_bh": (0, 1),
}

def parse(line, marker):
    return dict(re.findall(r"(\w+)=(-?\w+)", line.split(marker, 1)[1]))

def require_fields(row, **fields):
    for field, value in fields.items():
        assert row[field] == str(value), (field, value, row)

def verify_writer(events, pi, case):
    low = events[("L", "with_waiter")]
    high = events[("H", "waiting")]
    released = events[("L", "released")]
    got_lock = events[("H", "acquired")]
    require_fields(low, base=79, eff=19 if pi else 79, cpu=1,
                   readers=0, writers=1, evidence=1)
    require_fields(released, tid=low["tid"], base=79, eff=79, evidence=0)
    require_fields(high, base=19, eff=19, cpu=2, state=2 if pi else 0,
                   readers=0, writers=1)
    readers, writers = (1, 0) if case == "writer_reader" else (0, 1)
    require_fields(got_lock, tid=high["tid"], readers=readers, writers=writers)
    assert low["tid"] != high["tid"]
    assert int(high["evidence"]) > 0
    assert events[("L", "acquired")]["sequence"] < high["sequence"]
    assert high["sequence"] < low["sequence"] < released["sequence"] < got_lock["sequence"]

def verify_readers(events):
    first = events[("R1", "shared")]
    second = events[("R2", "shared")]
    require_fields(first, base=79, eff=79, readers=2, writers=0, evidence=1)
    require_fields(second, base=59, eff=59, readers=2, writers=0, evidence=1)
    last = events[("R1", "last")]
    require_fields(last, tid=first["tid"], base=79, eff=79, readers=1, writers=0)
    require_fields(events[("W", "acquired")], readers=0, writers=1)
    assert first["tid"] != second["tid"]
    assert last["sequence"] < events[("R1", "released")]["sequence"]
    assert events[("R1", "released")]["sequence"] < events[("W", "acquired")]["sequence"]

def main():
    output = Path(sys.argv[1])
    pairs = int(sys.argv[2])
    counts = collections.Counter()
    for log in sorted(output.rglob("*.serial.txt")):
        serial = log.read_text(errors="replace")
        modes = re.findall(r"\bP63TL_BEGIN pi=([01]) control=0", serial)
        assert len(modes) == 1, log
        pi = int(modes[0])
        assert not re.search(r"Kernel panic|BUG:|Oops:|WARNING:.*at|soft lockup", serial), log
        ends = re.findall(r"P63TL_END case=(\w+) violations=(\d+)", serial)
        assert collections.Counter(ends) == collections.Counter((case, "0") for case in CASES), log
        events = collections.defaultdict(dict)
        native = {}
        pulses = {}
        for sequence, line in enumerate(serial.splitlines()):
            if "P63TL case=" in line:
                row = parse(line, "P63TL ")
                key = row["role"], row["phase"]
                assert key not in events[row["case"]], (log, row)
                events[row["case"]][key] = dict(row, sequence=sequence)
            if "P63TL_PULSE " in line:
                row = parse(line, "P63TL_PULSE ")
                assert row["case"] not in pulses, (log, row)
                pulses[row["case"]] = row
            if "P63TL_NATIVE " in line:
                row = parse(line, "P63TL_NATIVE ")
                assert row["op"] not in native, (log, row)
                native[row["op"]] = row
        assert set(events) == CASES and set(native) == set(NATIVE_OPERATIONS), log
        assert set(pulses) == {"writer_reader", "writer_writer"}, log
        try:
            for case in ("writer_reader", "writer_writer"):
                require_fields(pulses[case], active=pi, owner_on_cpu=1-pi, done=1, cpu=1, base=9)
                assert int(pulses[case]["active"]) + int(pulses[case]["owner_on_cpu"]) == 1
                verify_writer(events[case], pi, case)
                counts[(pi, case)] += 1
            verify_readers(events["readers_writer"])
            counts[(pi, "readers_writer")] += 1
            for op, (irq, bh) in NATIVE_OPERATIONS.items():
                require_fields(native[op], irq=irq, bh=bh, after=0, restored=1)
                assert int(native[op]["held"]) > 0, native[op]
                counts[(pi, op)] += 1
        except AssertionError as err:
            raise AssertionError(log) from err
        counts[(pi, "boots")] += 1
    assert counts[(0,"boots")] == counts[(1,"boots")] == pairs, counts
    print("pi,check,passed")
    for (mode, check), count in sorted(counts.items()):
        print(f"{mode},{check},{count}")

if __name__ == "__main__":
    main()
