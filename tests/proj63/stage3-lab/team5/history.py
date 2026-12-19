#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Recompute historical descriptors from archived tables/receipts. No guest operations."""
import csv
import hashlib
import json
import re
from pathlib import Path
from statistics import median
import tarfile

ROOT = Path(__file__).resolve().parent.parent / "repo"
EV = ROOT / "evidence/proj63"
DIAG = EV / "2026-12-15-p0/diagnostics"
SOURCES = {}


def sha(f):
    h = hashlib.sha256(f.read_bytes()).hexdigest()
    SOURCES[str(f.relative_to(ROOT))] = h
    return h


def csvrows(f):
    sha(f)
    with f.open() as stream:
        return list(csv.DictReader(stream))


def describe(blocks, new, base, key):
    changes = [(b[new][key] / b[base][key] - 1) * 100 for b in blocks]
    return dict(n=len(changes), median_pct=median(changes),
                decreased=sum(p < 0 for p in changes), by_block_pct=changes)


def tcg():
    dataset = csvrows(EV/"2026-12-07-route-stage3/metrics.csv")
    blocks = [{} for _ in range(6)]
    fields = {("solo","read","operations_per_second"):"read",
              ("solo","write","operations_per_second"):"write",
              ("latency","writer","p99_wait_ns"):"p99",
              ("mixed","W2","acquisitions_by_cut"):"W2",
              ("mixed","W2","waiting_at_cut"):"waiting",
              ("mixed","W2","not_acquired_by_drain"):"undrained"}
    for r in dataset:
        k = fields.get((r["case"],r["scope"],r["metric"]))
        if k is not None:
            row = blocks[int(r["block"])-1].setdefault(r["arm"], {})
            if k in row:
                raise ValueError("duplicate metric")
            row[k] = float(r["value"])
    keys = ["native","off","on"]
    result = {}
    for k in keys:
        zeros = [b[k] for b in blocks if b[k]["W2"] == 0]
        if not all(r["waiting"] == 1 and r["undrained"] == 0 for r in zeros):
            raise ValueError("zero window lacks residual acquisition")
        result[k] = dict(zero=len(zeros), n=len(blocks))
    for base in ("off","native"):
        result["on_vs_"+base] = {k:describe(blocks,"on",base,k) for k in ("read","write","p99")}
    return result


def old_receipts(test, base, new):
    blocks = [{} for _ in range(6)]
    serials = set()
    for f in sorted((DIAG/test/"timed").glob("*/receipt.json")):
        sha(f)
        d = json.loads(f.read_text())
        arm = d.get("arm", d.get("transport"))
        b = blocks[d["block"]-1]
        if arm in b or arm not in (base,new) or d["stem"] != f.parent.name or d["serial"] in serials:
            raise ValueError(f)
        serials.add(d["serial"])
        b[arm] = d
    if len(serials) != 12:
        raise ValueError("missing receipt")
    result = {a:dict(zero=sum(b[a]["w2"][0]==0 for b in blocks),
                    tsc_warning=sum(b[a]["tsc_warning"] for b in blocks),
                    W2_max_ns=max(b[a]["w2"][2] for b in blocks)) for a in (base,new)}
    result[new+"_vs_"+base] = {k:describe(blocks,new,base,k) for k in ("read","p99")}
    return result


def tiers():
    folder = EV/"2026-12-16-latency/pressure/tiers2"
    table = csvrows(folder/"tiers-cases.csv")
    pairs = csvrows(folder/"paired50.csv")
    result = {}
    for arm in "NPDT":
        subset = [row for row in table if row["arm"] == arm]
        if len(subset) != 16:
            raise ValueError("missing pressure row")
        result[arm] = dict(both=sum(int(x["both"]) for x in subset),
                          min_service=min(int(x[k]) for x in subset for k in
                                          ("low_first","low_second","mid_first","mid_second")),
                          max_ns={k:max(int(x[k+"_max_ns"]) for x in subset) for k in ("low","mid","high")})
    result["T_vs_D"] = dict(n=len(pairs), increased_fifo50_peak=sum(int(x["T_max_ns"]) > int(x["D_max_ns"])
                for x in pairs), fifo50_service_pct=median(100*(int(x["T_count"])/int(x["D_count"])-1)
                for x in pairs))
    return result


def failures():
    result = {}
    for name, path in (("clean-C",ROOT/"log/cooperation/workload-rwsem-mttcg.serial"),
                       ("transport",DIAG/"transport_timed/01-2-trampoline.serial.txt")):
        lines = path.read_text().splitlines()
        selected = {i:s for i,s in enumerate(lines,1) if re.search(
            r"Command line:|Oops:|RIP: 0010:|CPU: \d+ UID:|Kernel panic|static_call_(transform|update)\+|"
            r"bpf_raw_tp_link_attach\+|tracepoint_add_func\.|dup_mmap\+|copy_process\+|kernel_clone\+|"
            r"Switched to clocksource|Marking .*unstable|scheduler clock unstable",s)}
        result[name] = dict(sha256=sha(path), source_rows=selected)
    archive = ROOT/"tests/cooperation/clean-c-guests.tar.xz"
    sha(archive)
    with tarfile.open(archive, "r:xz") as t:
        result["archived_workload_cpio"] = hashlib.sha256(t.extractfile("workload.cpio").read()).hexdigest()
    return result


if __name__ == "__main__":
    print(json.dumps(dict(tcg_table=tcg(), kvm_receipts=old_receipts("kvm_check","native","on"),
          skip_receipts=old_receipts("skip_empty","reference","candidate"), tiers2_table=tiers(),
          failures=failures(), files=SOURCES), indent=2))
