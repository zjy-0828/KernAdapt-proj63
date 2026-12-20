#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read-only review of xtra02. Exit zero means the recorded failure was reproduced in the logs."""
import hashlib
import json
import re
from pathlib import Path

A = Path(__file__).resolve().parents[1]
S = A.parents[1]
P = S/"logs/xtra02/attribution.json"
H = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
J = lambda p: json.loads(p.read_text())
CONFIG = "a63ec1a1c3ee07228ac5f80506a2a05267e40b3b563e580abf604f1ad229a4fb"
FIXTURE = "90b6163cf09e26b188bd668384ebe93b82299fbcfe57bf7606e12a362e27f062"
build_pins = {"10": "2d6811b4f9983ffce790d86120ef3abff0238cd8c00286f66e53a98821f9ff94",
              "01": "e76ae5e6936d889ec479b0397ef1732e9294699ed9c1f2f121a235996a071f0f"}
folders = {"00": S/"cancel01", "11": S/"cancel02", "10": A/"a01/claim-only",
           "01": A/"a01/signal-only"}


def need(ok, why):
    if not ok:
        raise ValueError(why)


def verify_build(code, d, result):
    b = J(d/"built.json")
    need(H(d/"built.json") == build_pins[code] and code == b["code"], "build record")
    need(b["kernel"] == result["kernel"] == H(d/"bzImage"), "image")
    need(H(d/"build.jsonl") == b["calls"], "build commands")
    calls = [json.loads(x) for x in (d/"build.jsonl").read_text().splitlines()]
    need(len(calls) == 7 and all(c["exit"] == 0 for c in calls) and
         calls[-1]["end"] < result["start"], "build exit")
    for name, pin in b["files"].items():
        need(H(d/name) == pin, name)
    need(H(d/"embedded.config") == CONFIG and H(d/"ka3_cancel.c") == FIXTURE, "fixture")
    ref = S/("cancel02" if code[0] == "1" else "cancel01")
    need(all(H(d/f) == H(ref/f) for f in ("Makefile", "rwsem.c")), "claim toggle")
    need(H(d/"rtmutex.c") == H(S/("cancel02/rtmutex.c" if code[1] == "1" else "lab/rtmutex.c.F"))
         and H(d/"rwbase_rt.c") == H(S/"cancel02/rwbase_rt.c"), "signal toggle")
    src = (d/"ka3_cancel.c").read_text().splitlines()
    for i, part in {29: "LIMIT (5 * HZ)", 100: "wait_for_completion_timeout(event, LIMIT)",
                    367: "await(&first->ready)", 414: "await(&r->done)", 415: "await(&first->done)",
                    424: "response <= 5ULL * NSEC_PER_SEC", 437: "down_write_trylock(&subject)",
                    441: "rechecked++", 443: "clean=1 reacquire=1", 538: "ordered(1)",
                    539: "races(3)", 540: "progress(1)", 541: "releases(4)",
                    559: "serial == rechecked"}.items():
        need(part in src[i-1], i)


def ordered(raw, count):
    rows = [dict(field.split("=") for field in x.split())
            for x in re.findall(r"KA_CANCEL ROW (.* group=ordered .*)", raw)]
    need(len(rows) == count, "ordered count")
    signals = {}
    for j, r in enumerate(rows):
        run, slot, grant = j//4, j//2 % 2, j % 2
        need((int(r["n"]), int(r["run"]), int(r["slot"]), r["event"]) ==
             (j+1, run, slot, ("signal", "grant")[grant]), "order")
        need(r["i"] == r["multi"] == "0" and r["base"] == r["final"] == "89" and
             r["boost"] == "19" and r["clean"] == r["reacquire"] == "1", "state")
        send, sent, ret, rd, wr, out = [int(r[k]) for k in
                                        "send sent ret rd_unlock wr_unlock wr_out".split()]
        need(0 < send <= sent and rd <= int(r["rd_out"]), "times")
        if grant:
            need(r["rc"] == "0" and r["order"] == "1" and rd <= ret <= send <= sent <= wr <= out,
                 "grant")
        else:
            ns = ret-send
            need(r["rc"] == "-4" and r["order"] == "0" and r["retained"] == "89" and
                 wr == out == 0 and max(sent, ret) <= rd and
                 0 <= ns == int(r["response"]) <= 5_000_000_000, "cancel")
            signals[f"run{run}-slot{slot}"] = dict(response_ns=ns, w_cpu=int(r["w_cpu"]),
                                                  within100ms=ns <= 100_000_000)
    return signals


def count_rechecks(raw, cell):
    """Separate direct per-row evidence, hidden checks and the ordered-only summary."""
    detail = []
    for line, s in enumerate(raw.splitlines(), 1):
        if "KA_CANCEL ROW " not in s:
            continue
        r = dict(f.split("=") for f in s.split("KA_CANCEL ROW ")[1].split())
        group = (["ordered"]*8 + ["run"]*3 + ["sleep"]*3 + ["reuse"]*3)[len(detail)]
        need(int(r["n"]) == len(detail)+1 and r["group"] == group and
             r["clean"] == r["reacquire"] == "1", "per-row recheck")
        detail.append(dict(line=line, n=int(r["n"]), group=group, event=r["event"],
                           rc=int(r["rc"]), reacquire=int(r["reacquire"])))
    need(len(detail) == (17 if cell else 6), "detail")
    summaries = {}
    if cell:
        need(cell["grants"] == 4 and cell["reacquired"] == 8, "ordered totals")
        need(raw.count("KA_CANCEL PROGRESS last=1 count_cancel=1 downgrade=1 empty_try=3 clean=1") == 1
             and re.search(r"KA_CANCEL RELEASE n=4 multi=4 slow=4 deferred=0 p99_ns=\d+ max_ns=\d+ balanced=1", raw),
             "hidden rechecks")
        # SIG_FIRST occurs once in progress and twice in releases.
        cancelled = sum(r["rc"] == -4 for r in detail)+3
        m = re.search(r"KA_CANCEL END mode=smoke total=24 cancel=(\d+) within100ms=(\d+) grants=(\d+) reacquire=(\d+)", raw)
        need(m and (int(m[1]), int(m[3]), int(m[4])) ==
             (cancelled, 24-cancelled, 24) and int(m[2]) <= cancelled, "guest totals")
        summaries.update(progress=dict(n=[18,19,20], inferred_rechecks=3),
                         releases=dict(n=[21,22,23,24], inferred_rechecks=4))
    else:
        need("KA_CANCEL PROGRESS" not in raw and "KA_CANCEL RELEASE" not in raw, "interrupted")
    return dict(rows=detail, summaries=summaries, confirmed=len(detail)+sum(
        x["inferred_rechecks"] for x in summaries.values()),
        ordered_summary=cell["reacquired"] if cell else None,
        guest_end_reacquire=int(m[4]) if cell else None)


def main():
    need(H(P) == "d43b9afcbfc2ff17c8f905169d1e991472e3fa273184f0c679734e7afe3fd1e7", "xtra02")
    data = J(P)
    need(P.with_suffix(".rc").read_text().strip() == "1" and data["bit_order"] == ["claim", "signal"]
         and set(data["cells"]) == {"00", "01", "11"} and data["missing"] == ["10"], "phase")
    out = {"attribution_rc": 1, "attribution_sha256": H(P), "arms": {}}
    runtime, spans = set(), []
    for code, d in folders.items():
        g = d/"smoke"
        result, original = J(g/"result.json"), J(g/"identity.json")
        ok = code != "10"
        need(H(d/".config") == CONFIG and result["ok"] is ok and result["exit"] == 0 and
             original["ok"] is False and all(result[k] == v for k, v in original.items() if k != "ok"),
             "identity")
        if code in build_pins:
            verify_build(code, d, result)
        runtime.add(tuple(result[k] for k in ("boot", "initrd", "bios", "qemu")))
        spans.append((result["start"], result["end"]))
        q = [json.loads(line) for line in (g/"qmp.jsonl").read_text().splitlines()]
        answers = {m["id"]: m["return"] for m in q if "return" in m}
        need(answers[2]["running"] is False and answers[3]["enabled"] is True and
             result["cpus"] == 4 and [r["cpu-index"] for r in answers[4]] == [0, 1, 2, 3]
             and [m["event"] for m in q if "event" in m] ==
             (["RESUME", "SHUTDOWN"] if ok else ["RESUME"]), "KVM")
        need((g/"schedstat.after.json").exists() == ok, "after pins")
        for stage in (("before", "after") if ok else ("before",)):
            pins = J(g/f"schedstat.{stage}.json")
            need(all(pins[str(r["thread-id"])]["affinity"] == [2*r["cpu-index"]+2]
                     for r in answers[4]), "pinning")
        raw = (g/"serial.log").read_text()
        need(raw.count("KA_CANCEL BEGIN mode=smoke cpus=4") == 1 and
             raw.count("Kernel command line: "+result["cmd"][-1]+"\n") == 1 and
             result["cmd"][-1].endswith("ka_cancel=smoke"), "smoke")
        signals = ordered(raw, 8 if ok else 6)
        arm = dict(kernel=result["kernel"], serial=H(g/"serial.log"), ok=ok, qemu_exit=result["exit"],
                   ordered_completed=8 if ok else 6, completed_signals=signals,
                   command_line=result["cmd"][-1], rechecks=count_rechecks(raw, data["cells"].get(code)))
        if ok:
            c = data["cells"][code]
            need(c["serial"] == arm["serial"] and c["kernel"] == arm["kernel"] and
                 c["signals"] == signals and raw.count("KA_GUEST_DONE") == 1 and
                 re.search(r"KA_CANCEL END mode=smoke total=24 .*reacquire=24", raw)
                 and "Kernel panic" not in raw, code)
        else:
            err = data["errors"][code]
            for f in ("build.jsonl", "smoke/qmp.jsonl", "smoke/serial.log", "smoke/result.json"):
                need(H(d/f) == err[f], f)
            need("guest incomplete" in result["error"] and "KA_GUEST_DONE" not in raw and
                 "KA_CANCEL END" not in raw and raw.count("KA_CANCEL ROW") == 6 and
                 raw.count("Kernel panic") == 1, "incomplete claim-only guest")
            m = re.search(r"Kernel panic - not syncing: KA_CANCEL FAIL n=7 line=100 "
                          r"test=wait_for_completion_timeout\(event, LIMIT\) "
                          r"send=(\d+) sent=(\d+) now=(\d+)", raw)
            need(m, "original timeout")
            start, sent, now = map(int, m.groups())
            need(0 < start <= sent and now-sent >= 5_000_000_000, "timeout interval")
            arm.update(interrupted=dict(n=7, run=1, slot=1, event="signal", multi=0, line=100,
                                        send=start, sent=sent, now=now, send_to_panic_ns=now-start,
                                        sent_to_panic_ns=now-sent, response_ns=None, rc=None,
                                        wait_site=None, reacquire=None), unstarted=list(range(8, 25)))
        out["arms"][code] = arm
    spans.sort()
    need(len(runtime) == 1 and all(a[1] < b[0] for a, b in zip(spans, spans[1:])), "timeline")
    for edge, record in data["descriptive_pairs"].items():
        a, b = edge.split("->")
        need(record["delta_ns"] == {k: data["cells"][b]["signals"][k]["response_ns"]-v["response_ns"]
                                    for k, v in data["cells"][a]["signals"].items()}, edge)
    print(json.dumps(out, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
