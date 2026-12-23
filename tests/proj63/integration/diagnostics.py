"""Recheck the *limits* of dated evidence. No compiler, kernel, VM, or live measurements."""
import hashlib
import json
from pathlib import Path
import runpy
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[2] / "evidence/proj63/2026-12-15-p0"
D = DATA / "diagnostics"


def need(ok, reason):
    if not ok:
        raise ValueError(reason)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return path.read_text(encoding="utf-8", errors="replace")


def record(path):
    return json.loads(path.read_bytes())


def build():
    src = runpy.run_path(str(HERE / "source.py"))
    kit, log = src["KIT"], DATA / "build"
    patches, pre, post = src["audit"]()
    receipt = record(DATA / "source-roundtrip.json")
    need(receipt["base"] == src["BASE"] and receipt["kit"] == src["ORIGINAL_MANIFEST"]
         and receipt["kernel_built"] is False and receipt["guests"] == 0, "source receipt scope")
    order = [(s["name"], s["reverse"], s["exit"]) for s in receipt["steps"]]
    need(order == [(k, False, 0) for k in patches] + [(k, True, 0) for k in reversed(patches)]
         and receipt["series"] == {k: src["sha"](v) for k, v in patches.items()}
         and receipt["restored"] == pre and receipt["postimage"] == post, "sparse patch receipt")
    for name in ("preimage.sha256", "postimage.sha256", "both.config"):
        need(sha(kit / name) == sha(log / name), name)
    guest = record(DATA / "guest/status.json")
    link, steps = read(log / "link.txt").splitlines(), read(log / "steps.log")
    need("make_or_timeout_exit=0" in link and "actual_final_config=" + guest["config"] in link
         and guest["config"] == sha(kit / "both.config")
         and guest["kernel"] + "  arch/x86/boot/bzImage" in link
         and "Kernel: arch/x86/boot/bzImage is ready" in read(log / "full.log")
         and sha(log / "full.log") in steps and steps.strip().endswith("COLD_FIVE_PASS"), "P0 link")
    for name, rc in (("w1-final.PTCzcdqD", 2), ("w1-d1.oeUnIlwg", 2), ("w1-d2.DaUu0WnW", 0)):
        text = read(D / name / "link.txt")
        need(" W=1 " in text and f"make_or_timeout_exit={rc}" in text
             and (" KCFLAGS=-Wno-error=suggest-attribute=format " in text) == (rc == 0), name)
    print("Recorded P0 link matches guest digest | W=1 normal exit 2, relaxed KCFLAGS exit 0")


def journal(path, expected):
    parts = path.read_bytes().splitlines(keepends=True)
    need(len(parts) == expected, str(path))
    prev, rows = "0" * 64, []
    for i, line in enumerate(parts):
        row = json.loads(line)
        need(row["i"] == i and row["prev"] == prev, f"journal line {i+1}")
        rows.append(row)
        prev = hashlib.sha256(line).hexdigest()
    return rows


def ww():
    for arm, n in (("M0", 47), ("M1", 50)):
        rows = journal(D / f"ww/ww-o2-{arm.lower()}.once/journal.jsonl", n)
        exits = [x for x in rows if x["event"] == "exit" and x["phase"] == "init/proj63_ww_smoke.o"]
        need(len(exits) == 1 and exits[0]["rc"] == exits[0]["diag"] == 0
             and rows[-1]["status"] == f"O2_{arm}_OBJECT_ONLY" and not rows[-1]["runtime"], arm)
    path = D / "ww/ww-o3-link.once"
    rows = journal(path / "journal.jsonl", 129)
    obs = record(path / "interrupted-observation.json")
    last, status = rows[-1], obs["status_by_arm"]
    need(obs["journal"]["sha"] == sha(path / "journal.jsonl") and obs["journal"]["last"] == last
         and (last["arm"], last["phase"], last["event"]) == ("M0", "bzImage", "heartbeat")
         and not any(x.get("arm") == "M1" for x in rows)
         and obs["observed_M0_files"]["arch/x86/boot/bzImage"] is None
         and status["M0_bzImage_exit"] is None and status["M0_compiler_result_unknown"]
         and not any(status[k] for k in ("M1_began", "guest_run", "pair_present", "accepted")), "O3")
    print("#14 earlier P0 batch only | M0 link interrupted (unknown exit), M1 link unstarted, no guests")
    print("Separate later TCG receipts require make replay-cloud-1215 with the review repository.")


def trace():
    for name, count in (("gate-original", 272), ("gate-trampoline", 276)):
        path = D / "trace" / name / "serial.txt"
        need(sha(path) == record(path.with_name("boot.json"))["serial_sha"], name)
        events = [dict(w.split("=", 1) for w in line.split()[1:]) for line in read(path).splitlines()
                  if line.startswith("RWSEM_PI ns=")]

        def keys(kind):
            return [(e["sem"], e["owner"]) for e in events if e["kind"] == str(kind)]

        need(len(keys(2)) == 21 and keys(2) == keys(3) and len(keys(14)) == count and keys(14) == keys(8)
             and all(int(e["after"]) - int(e["before"]) == 500000 for e in events if e["kind"] == "8")
             and {s for s, _ in keys(2)}.isdisjoint(s for s, _ in keys(8)), name)
    panic = read(D / "transport_timed/01-2-trampoline.serial.txt")
    need("Kernel panic - not syncing: Fatal exception in interrupt" in panic, "missing failure")
    print("#20 | 21 PI pairs per trace, 272/276 slices on disjoint locks | timed trampoline panic retained")


def timing():
    compat = D / "n16_compat/u.serial"
    runs = [compat, compat.with_name("e.serial")] + sorted((D / "n16_order_c_run").rglob("serial"))
    need(len(runs) == 6, "16 KiB serials")
    for path in runs:
        lines = read(path).splitlines()
        for mode, n in ((0, 8), (1, 128)):
            rows = [line.split()[2] for line in lines if line.startswith(f"FIXTURE_ROW mode={mode} ")]
            need(rows == [f"seq={i}" for i in range(n)] and "FIXTURE_DONE" in lines, str(path))
    need(any("bg0_work=0 bg0_cpu=0 " in line for line in read(compat).splitlines()
             if line.startswith("FIXTURE_MODE mode=0 ")), "compatibility zero progress")
    text = read(D / "n16_order_c_run/execution/n16-order1-a1-u/serial")
    need("N16_SNAPSHOT after hpet " in text and "sched_clock: Marking unstable" in text, "clock warning")
    print("16 KiB | six diagnostics only | zero progress and clock warning on separate runs")


def receipts(batch, a, b, expected):
    # These two folders have decoded receipts only. A matching serial ID is not a raw replay.
    rows = {}
    for path in (D / batch / "timed").glob("*/receipt.json"):
        r, boot = record(path), record(path.with_name("boot.json"))
        arm = r["arm"] if batch == "kvm_check" else r["transport"]
        key = (r["block"], arm)
        need(key not in rows and r["serial"] == boot["serial_sha"] and r["stem"] == path.parent.name
             and (batch != "kvm_check" or r["benchmark_clock"] == "hpet"), str(path))
        rows[key] = r
    blocks = range(1, 7)
    need(set(rows) == {(i, arm) for i in blocks for arm in (a, b)}, batch)
    ratios = [round(median(rows[i, a][k] / rows[i, b][k] for i in blocks), 6) for k in ("p99", "read")]
    zeros = [sum(rows[i, arm]["w2"][0] == 0 for i in blocks) for arm in (a, b)]
    need((ratios, zeros) == expected, batch)
    print(f"Receipts only | {batch} {a}/{b} | P99/read ratios {ratios} | W2 zero counts {zeros}")


if __name__ == "__main__":
    try:
        build()
        ww()
        trace()
        timing()
        receipts("kvm_check", "on", "native", ([0.975949, 0.885557], [3, 0]))
        receipts("skip_empty", "candidate", "reference", ([0.957689, 0.863566], [4, 3]))
    except (OSError, KeyError, ValueError) as exc:
        sys.exit("STOP: " + str(exc))
