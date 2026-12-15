"""Run the two existing, separate offline checks and compare their frozen JSON results."""
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
GROUP = ROOT / "evidence/proj63/2026-12-06-reader-group-recheck/measurement.tar.gz"


def replay(script, receipt, *args):
    actual = subprocess.check_output(
        [sys.executable, "-IB", HERE / script, *args], timeout=60)
    result = json.loads(actual)
    if result != json.loads((HERE / receipt).read_bytes()):
        raise ValueError("offline result changed: " + receipt)
    return result


def main():
    model = replay("reader_slot_model.py", "results.json")
    valid = [v["states"] for v in model.values() if "states" in v]
    errors = [v["rejected"] for v in model.values() if "rejected" in v]
    if valid != [9595, 11287, 16215] or len(errors) != 5:
        raise ValueError("reader model coverage")
    print("OFFLINE model |", valid, "| 5 counterexamples, including V5 late publication")
    print("V5:", " -> ".join(model["V5"]["shortest"]))
    group = replay("recheck_group.py", "group-replay.json", GROUP)
    cases = sum(n for k, n in group["counts"].items() if ":" in k)
    if cases != 60 or group["distinct_archived_serials"] != 20 or group["negative_mutations_rejected"] != 5:
        raise ValueError("three-slot archive coverage")
    print("OFFLINE historical three-slot group | 20 serials, 60 cases, 5 mutations rejected")
    print("Separate from the two-slot V5 mechanism. No new kernel or guest.")


if __name__ == "__main__":
    main()
