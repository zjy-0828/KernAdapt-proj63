"""Verify successful killable acquisition on two real registered reader guards."""
import json
from pathlib import Path
import re
import sys


def require(ok, message):
    if not ok:
        raise ValueError(message)


def audit(text):
    require(not re.search(r"WARNING:|\bBUG:|kernel BUG at|kernel panic|lockup|Oops:|turning off lock debugging|"
                          r"invalid wait context|circular locking dependency|blocked for more than|"
                          r"scheduling while atomic|detected stalls|CANCEL_ABORT|SCX_BUG|libbpf:.*failed|"
                          r"P63CAN_CANCEL|phase=before_signal", text, re.I),
            "unexpected fault or cancellation")

    def records(label):
        for line in text.splitlines():
            if label + " " in line:
                fields = line.split(label + " ", 1)[1].split()
                row = dict(f.split("=", 1) for f in fields)
                require(len(row) == len(fields), label)
                yield row

    def one(items):
        result, = items
        return result

    marks = ['scheduler "lockcoop" enabled', 'CANCEL_BEGIN ', 'P63CAN_HELD ', 'P63CAN_DONATED ',
             'P63CGRANT ', 'P63CGRANT_DONE ', 'CANCEL_TRIGGER_RETURN',
             'scheduler "lockcoop" disabled (unregistered from user space)',
             'EXIT: unregistered from user space', 'CANCEL_FINISH ', 'reboot: Power down']
    order = [text.index(m) for m in marks]
    require(order == sorted(order) and all(text.count(m) == 1 for m in marks), "guest order")
    require(one(records("CANCEL_BEGIN")) == one(records("CANCEL_FINISH")), "loader identity")
    require(len(re.findall(r"^ debug_locks:\s+1$", text, re.M)) == 2, "lockdep")
    held, first, second, done, totals = map(lambda tag: one(records(tag)),
        ("P63CAN_HELD", "P63CAN_DONATED", "P63CGRANT", "P63CGRANT_DONE", "RWSEM_PI_TOTAL"))
    sem, writer = held["sem"], held["writer"]
    owners = (held["r0"], held["r1"])
    guards = (held["guard"], second["second_guard"])
    require(len({writer, *owners}) == 3 and all(int(x) > 0 for x in (writer, *owners)), "actors")
    require(guards[0] != guards[1] and all(int(x, 16) > 0 for x in (sem, *guards)), "objects")
    require(held["base"] == "120" and held["ext"] == "1" and first["writer"] == writer and
            first["sem"] == sem and first["wait_guard"] == guards[0] and first["r0"] == owners[0] and
            first["priority"] == "19" and first["other"] == "120" and first["rt"] == "1", "first reader")
    require(second["second"] == owners[1] and second["second_prio"] == "19" and
            second["entered"] == "0", "second reader")
    require(done == dict(nosignal="1", rc="0", entered="1", restored="2", reacquire="1"), "writer")
    for k, v in dict(donated=2, restored=2, replaced=0, lost=0, failed=0, pressure_fault=0).items():
        require(int(totals[k]) == v, k)
    events = [e for e in records("RWSEM_PI") if e["sem"] == sem]
    windows = []
    t = [int(held["ns"])]
    for slot, (owner, guard) in enumerate(zip(owners, guards)):
        selected = [e for e in events if e["owner"] == owner and e["waiter"] == writer
                    and e["backend"] == guard and int(e["role"]) == slot + 2]
        wait, donation, restore, release = [one(e for e in selected if int(e["kind"]) == k)
                                             for k in (1, 2, 3, 4)]
        require([donation["donor"], donation["before"], donation["after"], restore["before"],
                 restore["after"]] == [writer, "120", "19", "19", "120"], "donation/restore")
        lo, hi = int(donation["ns"]), int(restore["ns"])
        require(not any(e["kind"] == "8" and e["owner"] == owner and lo <= int(e["ns"]) <= hi
                        for e in events), "extra grant")
        windows.append([lo, hi])
        t.extend([int(wait["ns"]), lo])
        if slot == 0:
            t.append(int(first["ns"]))
        t.extend([hi, int(release["ns"])])
    ret = one(e for e in events if e["kind"] == "5" and e["waiter"] == writer)
    require(ret["result"] == "0" and ret["after"] == writer and ret["backend"] == guards[1], "return")
    t.append(int(ret["ns"]))
    require(all(a < b for a, b in zip(t, t[1:])), "causal order")
    return dict(status="PASS", sem=sem, writer=writer, readers=owners, windows=windows,
                acquired=True, restored=2, reacquired=True, in_window_grants=0)


if __name__ == "__main__":
    print(json.dumps(audit(Path(sys.argv[1]).read_text()), indent=2))
