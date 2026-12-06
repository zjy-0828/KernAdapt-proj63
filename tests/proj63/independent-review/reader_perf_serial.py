#!/usr/bin/env python3
"""Recompute lock timing and finite-window progress directly from cold-boot serials."""
import argparse
from bisect import bisect_left, bisect_right
import csv
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import re
from statistics import median


ARMS = ("native", "off", "on")
FAIR = ("equal", "mixed", "equal_paced", "mixed_paced")


def require(ok, why):
    if not ok:
        raise ValueError(why)


def write_rows(path, rows):
    with path.open("x", newline="") as f:
        w = csv.DictWriter(f, fieldnames=rows[0])
        w.writeheader()
        w.writerows(rows)


def nearest_rank(values, percent):
    rank = (len(values)*percent + 99)//100
    return sorted(values)[rank-1]


def fair_writers(records, scenario, begin, cut, drain, boot):
    """Public request and acquisition timestamps; cutoff is exclusive."""
    select = lambda tag: [r for r in records[tag] if r[0] == scenario]
    require(cut-begin == 250_000_000 and drain >= cut, "wrong pressure window")
    counts = {int(r[1]):int(r[2]) for r in select("FN")}
    require(len(select("FN")) == 3 and counts.keys() == {0,1,2}, "writer inventory")
    requests = {}
    for writer in range(3):
        spans = sorted(tuple(map(int,r[2:])) for r in select("FW") if int(r[1]) == writer)
        require([r[0] for r in spans] == list(range(counts[writer])), "incomplete writer sequence")
        previous = begin
        for _, request, acquire, release, active, _ in spans:
            require(previous <= request < cut and request <= acquire <= release <= drain,
                    "request, acquire or release timestamp")
            require(0 <= active <= 2, "reported active readers")
            previous = release
        requests[writer] = spans

    admission = {int(r[1]): tuple(map(int,r[2:])) for r in select("RA")}
    require(len(select("RA")) == 2 and set(admission) == {0,1}, "reader attempt inventory")
    readers = {}
    for reader in range(2):
        bins = sorted(tuple(map(int,r[2:])) for r in select("FR") if int(r[1]) == reader)
        require([r[0] for r in bins] == list(range(8)), "missing reader pressure bins")
        total = 0
        nonempty = 0
        for index, started, observed, first, last, _ in bins:
            low = begin + index * (cut-begin)//8
            high = begin + (index+1) * (cut-begin)//8
            require(0 <= observed <= started, "reader overlap counts")
            if started:
                require(low <= first <= last < high, "reader timing bin")
                total += started
                nonempty += 1
            else:
                require(first == last == 0, "empty reader timing bin")
        prime, attempts, early, late, first, last, late_at = admission[reader]
        require(0 <= late <= 1 and attempts == early+late and early >= 0, "reader requests and drain")
        require((not attempts and first == last == 0) or
                (attempts and begin <= first <= last < cut), "reader request times")
        require((not late and late_at == 0) or (late and cut <= late_at <= drain),
                "reader late-acquisition time")
        readers[reader] = (total, nonempty, attempts, early, late)


    result = []
    for writer, spans in requests.items():
        other_acquisitions = sorted(acq for who,seq in requests.items() if who != writer
                                    for _,_,acq,_,_,_ in seq if acq < cut)
        intervals = [(req,min(acq,cut)) for who,seq in requests.items() if who != writer
                     for _,req,acq,_,_,_ in seq if req < min(acq,cut)]
        other_starts = sorted(lo for lo,hi in intervals)
        other_ends = sorted(hi for lo,hi in intervals)
        overlapping = sum(req < min(acq,cut) and
                          bisect_left(other_starts,min(acq,cut)) > bisect_right(other_ends,req)
                          for _,req,acq,_,_,_ in spans)
        reissue = [y[1]-x[3] for x,y in zip(spans,spans[1:])]
        if scenario.endswith("_paced") and reissue:
            require(min(reissue) >= 200_000, "writer pacing floor")
        completions = [release for _,_,_,release,_,_ in spans if release < cut]
        acquisitions = [acq for _,_,acq,_,_,_ in spans if acq < cut]
        service_gaps = [b-a for a,b in zip([begin]+acquisitions, acquisitions+[cut])]
        waits = [min(acq, cut)-req for _,req,acq,_,_,_ in spans]
        # An acquisition by a peer strictly inside a public request-to-service interval.
        # This is observable even though kernel queue insertion times are unknown.
        bypass = [max(0, bisect_left(other_acquisitions,min(acq,cut)) -
                          bisect_right(other_acquisitions,req)) for _,req,acq,_,_,_ in spans]
        result.append(dict(**boot, case=scenario, writer=writer, duration_ns=cut-begin,
            attempts=len(spans), grants=len(acquisitions), completions=len(completions),
            late_grants=len(spans)-len(acquisitions), late_returns=len(spans)-len(completions),
            waiting_at_cut=sum(req < cut <= acq for _,req,acq,_,_,_ in spans),
            pending_age_ns=max((cut-req for _,req,acq,_,_,_ in spans if acq >= cut), default=0),
            max_observed_wait_ns=max(waits,default=0), max_no_grant_ns=max(service_gaps),
            max_peer_grants_during_wait=max(bypass,default=0),
            write_waits_overlapping_peer=overlapping,
            requests_observing_active_reader=sum(active>0 for _,_,_,_,active,_ in spans),
            min_write_reissue_ns=min(reissue,default=None),
            r0_runs=readers[0][0], r1_runs=readers[1][0],
            r0_attempts=readers[0][2], r1_attempts=readers[1][2],
            r0_read_grants=readers[0][3], r1_read_grants=readers[1][3],
            r0_read_pending=readers[0][4], r1_read_pending=readers[1][4],
            r0_active_bins=readers[0][1], r1_active_bins=readers[1][1]))
    return result


def inspect(path, stem, arm, boot_id, block):
    serial = path.read_text(errors="replace")
    require(serial.count("P63AP_DONE") == 1 and serial.count("reboot: Power down")==1, "incomplete boot")
    require(f"P63AP_BOOT id={boot_id}" in serial and f"P63AP_END id={boot_id}" in serial, "guest run ID")
    items = re.findall(r"\bP63AP ([A-Z]+) ([^\r\n]+)", serial)
    sections = {key: [line.split() for _,line in lines] for key,lines in
                groupby(sorted(items,key=lambda r:r[0]),key=lambda r:r[0])}
    expected = [str(int(arm!="native")),str(int(arm=="on"))]
    require(sections["CONFIG"] == [expected], "booted configuration")
    boot = dict(block=block, arm=arm, stem=stem)
    metric = dict(**boot)
    for mode in ("read","write"):
        runs = sorted(tuple(map(int,r[1:])) for r in sections["S"] if r[0] == mode)
        require([r[0] for r in runs] == list(range(16)), "solo batches")
        require(all(begin < end and ops==2048 for _,begin,end,ops,_ in runs), "solo timing/ops")
        metric["solo_"+mode+"_ops_s"] = 1e9 * sum(r[3] for r in runs)/sum(r[2]-r[1] for r in runs)

    latency = sorted(tuple(map(int,r)) for r in sections["L"])
    require([r[0] for r in latency] == list(range(1024)), "latency sample count/indices")
    holders = {(int(r[0]),int(r[1])):tuple(map(int,r[2:])) for r in sections["LR"]}
    require(len(holders) == len(sections["LR"]) == 2048, "reader sample count/indices")
    waits = []
    requests_with_two = 0
    boosted = 0
    for index,gate,request,acquire,release,active,_,mid_begin,mid_end,_ in latency:
        require(gate <= request <= acquire <= release and 0 <= active <= 2 and mid_begin <= mid_end,
                "latency endpoints")
        observers = [holders[index,who] for who in (0,1)]
        at_request = 0
        for held,begin,pre_unlock,up_return,eff,_ in observers:
            require(held <= gate <= begin <= pre_unlock <= up_return and pre_unlock <= acquire,
                    "reader ownership / writer acquisition")
            at_request += int(held <= request < pre_unlock)
            boosted += int(eff == 19)
        requests_with_two += int(at_request == 2)
        waits.append(acquire-request)
    metric.update(samples=len(waits), writer_p99_ns=nearest_rank(waits,99),
                  writer_max_ns=max(waits), requests_with_two_holders=requests_with_two,
                  priority19_reader_samples=boosted)

    windows = {r[0]:tuple(map(int,r[1:])) for r in sections["F"]}
    require(len(sections["F"])==len(FAIR) and set(windows)==set(FAIR), "fairness window inventory")
    writers = [row for case in FAIR for row in fair_writers(sections,case,*windows[case],boot)]
    return metric, writers


def summarize(metrics, writers, out):
    keys = ("solo_read_ops_s","solo_write_ops_s","writer_p99_ns","writer_max_ns")
    pairs = []
    for key in keys:
        for before,after in (("off","on"),("native","off"),("native","on")):
            x = [r[key] for r in metrics if r["arm"] == before]
            y = [r[key] for r in metrics if r["arm"] == after]
            changes = [100*(b/a-1) for a,b in zip(x,y)]
            pairs.append(dict(metric=key,before=before,after=after,n=len(changes),
                median_before=median(x),median_after=median(y),median_delta_pct=median(changes),
                q25_delta_pct=nearest_rank(changes,25),q75_delta_pct=nearest_rank(changes,75),
                positive=sum(d>0 for d in changes),negative=sum(d<0 for d in changes)))
    fair = []
    for case in FAIR:
        for arm in ARMS:
            for who in ("all",0,1,2):
                rows = [r for r in writers if r["arm"]==arm and r["case"]==case and
                        (who=="all" or r["writer"]==who)]
                fair.append(dict(case=case,arm=arm,writer=who,writer_windows=len(rows),
                    zero_attempts=sum(r["attempts"]==0 for r in rows),
                    zero_grants=sum(r["grants"]==0 for r in rows),min_grants=min(r["grants"] for r in rows),
                    median_grants=median(r["grants"] for r in rows),max_grants=max(r["grants"] for r in rows),
                    no_complete=sum(r["completions"]==0 for r in rows),
                    waiting_at_cut=sum(r["waiting_at_cut"] for r in rows),
                    max_observed_wait_ns=max(r["max_observed_wait_ns"] for r in rows),
                    max_no_grant_ns=max(r["max_no_grant_ns"] for r in rows),
                    max_peer_grants_during_wait=max(r["max_peer_grants_during_wait"] for r in rows),
                    total_attempts=sum(r["attempts"] for r in rows),
                    waits_overlapping_peers=sum(r["write_waits_overlapping_peer"] for r in rows),
                    requests_observing_active_reader=sum(r["requests_observing_active_reader"] for r in rows),
                    min_reader_active_bins=min(min(r["r0_active_bins"],r["r1_active_bins"]) for r in rows)))
    for name,rows in (("per-boot",metrics),("per-writer",writers),("paired",pairs),("service",fair)):
        write_rows(out/(name+".csv"),rows)


def main(args):
    protocol = json.loads((args.run/"protocol.json").read_text())
    require(protocol["blocks"] == args.blocks and args.blocks > 0, "unexpected block count")
    args.out.mkdir(parents=True,exist_ok=False)
    metrics, writers, hashes = [], [], set()
    for block in range(1,args.blocks+1):
        for arm in ARMS:
            stem = f"{block:02}-{arm}"
            file = args.run/(stem+".serial.txt")
            h = sha256(file.read_bytes()).hexdigest()
            require(h not in hashes,"duplicate boot")
            hashes.add(h)
            metric, rows = inspect(file,stem,arm,protocol["run_id"]+"-"+stem,block)
            metrics.append(metric)
            writers.extend(rows)
    summarize(metrics,writers,args.out)
    print(f"{len(hashes)} distinct raw boots, {sum(r['samples'] for r in metrics)} latency requests, "
          f"{len(writers)} writer-windows checked")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("run",type=Path)
    p.add_argument("--blocks",required=True,type=int)
    p.add_argument("--out",required=True,type=Path)
    main(p.parse_args())
