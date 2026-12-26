"""Mutation tests use one serial in memory. They are not additional guest runs."""
from pathlib import Path
import re
from runpy import run_path

here = Path(__file__).resolve().parent
audit = run_path(str(here / "validate-grant-online.py"))["audit"]
text = (here.parents[1] / "evidence/log/cooperation-cancel-v2/grant-2.serial").read_text()
good = audit(text)
sem = good["sem"]
owner = good["readers"][0]
lo, hi = good["windows"][0]
mid = (lo + hi) // 2
donation = next(e for e in text.splitlines() if f"ns={lo} kind=2 " in e and f"sem={sem} " in e)
guard = re.search(r"backend=(\w+)", donation)[1]
extra = (f"RWSEM_PI ns={mid} kind=8 site=4 sem={sem} backend={guard} role=2 mode=0 "
         f"owner={owner} waiter=0 donor=0 before=4000000 after=4500000 result=120\n")
cases = {
    "wrong donor": text.replace(donation, re.sub(r"donor=\d+", "donor=0", donation)),
    "writer absent": text.replace("rc=0 entered=1", "rc=0 entered=0"),
    "no second recovery": text.replace("restored=2 reacquire", "restored=1 reacquire"),
    "wrong guard": re.sub(r"second_guard=\w+", "second_guard=0", text),
    "in-window slice": text.replace("RWSEM_PI_TOTAL ", extra + "RWSEM_PI_TOTAL "),
    "lost event": text.replace(" lost=0 ", " lost=1 "),
    "kernel error": "Kernel panic - not syncing\n" + text,
    "wrong loader": text.replace("CANCEL_FINISH pid=", "CANCEL_FINISH pid=1"),
}
for label, mutated in cases.items():
    if text == mutated:
        raise ValueError("missing mutation: " + label)
    try:
        audit(mutated)
    except ValueError:
        continue
    raise ValueError("unexpected acceptance: " + label)
print("Guard online grant validator: rejected all", len(cases), "in-memory controls")
