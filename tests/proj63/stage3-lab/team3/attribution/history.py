#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Targeted offline checks of archived C and private v2 records, no new trials."""
from pathlib import Path
import hashlib
import json
import re

repo = Path(__file__).resolve().parents[2]/"repo"
logs = repo/"log/cooperation"
v2 = repo/"log/cooperation-cancel-v2"


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def load(path):
    return json.loads(path.read_text())


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record(raw, name):
    lines = [line.split(name+" ", 1)[1] for line in raw.splitlines() if name+" " in line]
    check(len(lines) == 1, name)
    return dict(x.split("=", 1) for x in lines[0].split())


def cancel(raw):
    held = record(raw, "P63CAN_HELD")
    donated = record(raw, "P63CAN_DONATED")
    done = record(raw, "P63CAN_DONE")
    result = record(raw, "P63CAN_CANCEL")
    check(held["sem"] == donated["sem"] == result["sem"] == done["sem"] and
          held["guard"] == donated["wait_guard"] and held["writer"] == donated["writer"] and
          held["r0"] == donated["r0"] and donated["priority"] == "19" and
          result["rc"] == "-4" and result["entered"] == "0" and
          result["held"] == done["drained"] == done["restored"] == "2" and
          result["gate_clear"] == result["edge_clear"] == done["reacquire"] == "1" and
          held["base"] == result["restored"] == "120", "cancel sequence")
    return int(result["ns"])-int(result["signal_ns"])


def serial(root, name, image):
    meta = load(root/(name+".host.json"))
    path = root/(name+".serial")
    check(meta["kernel_sha256"] == image and meta["serial_sha256"] == sha(path)
          and meta["qemu_rc"] == 0 and "tcg,thread=single" in meta["argv"]
          and "6,sockets=1,cores=6,threads=1" in meta["argv"], name)
    return path.read_text(), meta["serial_sha256"]


def main():
    original = load(logs/"cancel/derived-build.json")
    diag = load(logs/"cancel/diagnostic/derived-build.json")
    proto = load(v2/"build.json")
    check(original["config_sha256"] == original["frozen_c_config_sha256"] ==
          diag["config"] == proto["config"], "different C configs")
    plain = logs/"cancel/plain.serial"
    check(sha(plain) == original["plain_serial_sha256"], "plain")
    report = dict(frozen_c=original["frozen_c_kernel_sha256"], config=diag["config"],
                  fixture_c=original["kernel_sha256"], fixture_c_serial=sha(plain),
                  fixture_c_signal_to_restoration_ns=cancel(plain.read_text()), diagnostic=diag["image"],
                  v2=proto["image"])
    run, report["runnable_serial"] = serial(logs, "cancel-runnable-timeout", diag["image"])
    sent = record(run, "P63CDBG phase=after_signal")
    timeout = record(run, "P63CDBG phase=timeout")
    check(sent["edge"] == timeout["edge"] == record(run, "P63CAN_DONATED")["wait_guard"]
          and sent["gate"] == timeout["gate"] and int(sent["gate"], 16) and
          sent["writer"] == timeout["writer"] and
          all(x["pending"] == x["oncpu"] == x["onrq"] == "1" and x["r0prio"] == "19" and
              x["done"] == "0" for x in (sent, timeout)) and
          "Kernel panic" in run and "P63CAN_DONE" not in run, "timeout evidence")
    report["diagnostic_after_signal_to_timeout_ns"] = int(timeout["ns"])-int(sent["ns"])
    check(report["diagnostic_after_signal_to_timeout_ns"] >= 5_000_000_000, "deadline")
    sleep, report["sleeping_serial"] = serial(logs, "cancel-sleep-pass", diag["image"])
    check(record(sleep, "P63CDBG phase=before_signal")["oncpu"] == "0", "sleep")
    report["sleep_signal_to_restoration_ns"] = cancel(sleep)
    live, report["v2_live_example_serial"] = serial(v2, "live-1-1", proto["image"])
    check(record(live, "P63CDBG phase=before_signal")["oncpu"] == "0", "private guard")
    report["v2_live_example_signal_to_restoration_ns"] = cancel(live)
    # Remaining v2 cases use the archived audit summaries only.
    for case in ("live-1-1", "live-1-2", "live-2-1", "live-2-2", "grant-2", "grant-3"):
        audit = load(v2/(case+".audit.json"))
        check(audit["status"] == "PASS" and audit["in_window_grants"] == 0, case)
        if case.startswith("live"):
            check(audit["return_code"] == -4, case)
        else:
            check(audit["acquired"] and audit["reacquired"] and audit["restored"] == 2, case)
    report["v2_archived_online_audits"] = dict(cancel=4, grant=2)
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()

