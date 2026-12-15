#!/usr/bin/env python3
"""Offline: verify fixed captures and selected causal witnesses, not a new guest."""
from pathlib import Path
import csv
import hashlib
import json
import uuid

D=Path(__file__).resolve().parent
PINS={
    "live-1/serial.txt":"1299a686ef914e236349f86733c74e1d50bb1be8da9862dbb127d29a13402c62",
    "mtx-1/01-off.serial.txt":"dc0058512278e5e5d3991de2a0e591e0d1da180079b932cf71a3ccdc744e4c2f",
    "mtx-1/01-on.serial.txt":"08ff3e76f594aead8b8b8027293d3e5252c596c18b218f3e6043210950d2db23",
}
def check(value, message):
    if not value:
        raise ValueError(message)
def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
def record(path):
    return json.loads((D/path).read_text(encoding="utf-8"))
def option(args, name):
    check(args.count(name)==1, "ambiguous "+name)
    return args[args.index(name)+1]
def serial(path,meta):
    data=(D/path).read_text(encoding="utf-8").splitlines()
    check(PINS[path]==sha(D/path)==meta["serial_sha256"],path+" digest")
    cmd=meta["command"]
    check(meta["returncode"]==0 and option(cmd,"-accel")=="tcg","exit/accel")
    check([line.split("Kernel command line: ",1)[1] for line in data if "Kernel command line: " in line]==[option(cmd,"-append")],"append")
    check(sum("reboot: Power down" in s for s in data)==1,"shutdown")
    return data
def rows(lines,mark):
    for i,line in enumerate(lines,1):
        if mark in line:
            fields=line.split(mark,1)[1].split()
            row=dict(f.split("=",1) for f in fields)
            check(len(row)==len(fields),"duplicate field")
            yield i,row
def main():
    r=record("live-1/receipt.json")
    check(r["status"]=="pass" and r["identity"]=="2b35893a962987959c99762af96886c0fe455393","revision")
    check(sha(D/"live-1/11.config")==r["artifacts"][".config"],"Mixed config")
    lines=serial("live-1/serial.txt",r)
    token=str(uuid.UUID(r["uuid"]))
    check(option(r["command"],"-uuid")==token and option(r["command"],"-append").endswith(" proj63.audit="+token),"UUID")
    check([v["case"] for _,v in rows(lines,"P63M_BEGIN ")]==["mutex_rwsem","rwsem_mutex","cancel"],"cases")
    timeline=[(v["phase"],int(v["e2"]),i) for i,v in rows(lines,"P63M ") if v["case"]=="cancel"]
    check(timeline[:5]==[("base",89,249),("middle",59,251),("chain",19,253),("cancelled",59,255),("transfer",89,259)],"mixed cancellation")
    check([list(t) for t in timeline]==r["result"]["cancellation_phase_e2_line"],"reported phases")
    check("event=cancel_eintr" in lines[253] and "rc=-4" in lines[253],"H cancel")
    print("OFFLINE Mixed11 | guest UUID",token,"| L2",timeline[:5])
    run=record("mtx-1/run.json")
    check(run["pairs"]==1 and run["chain_protocol"]==1,"protocol")
    with (D/"mtx-1/samples.csv").open(encoding="utf-8",newline="") as f:
        samples=list(csv.DictReader(f))
    cases={"uncontended","inversion","multiple","cancel","fatal","chain_release","chain_cancel"}
    check(len(samples)==14 and all(x["valid"]=="1" and not x["errors"] for x in samples),"samples")
    for arm in ("off","on"):
        check({x["case"] for x in samples if x["group"]==arm}==cases,"coverage")
        m=record(f"mtx-1/01-{arm}.json")
        img=run["images"][arm]
        check(m["group"]==m["variant"]==arm and m["pair"]==1,"arm")
        check(sha(D/f"mtx-1/{arm}.config")==img["config_sha256"],"config "+arm)
        for flag in ("kernel","initrd"):
            check(option(m["command"],"-"+flag)==img[flag],"image "+arm)
        data=serial(f"mtx-1/01-{arm}.serial.txt",m)
        ev=[v for _,v in rows(data,"P63 event ")]
        chain=[int(v["eff"]) for v in ev if v["case"]=="chain_cancel" and v["role"]=="L2" and v["name"] in ("full_chain","after_cancel","post_B_release")]
        simple=[int(v["eff"]) for v in ev if v["case"]=="inversion" and v["role"]=="L" and v["name"] in ("held","after_H_blocked","after_unlock")]
        check(chain==([19,79,89] if arm=="on" else [89]*3),"chain "+arm)
        check(simple==([79,19,79] if arm=="on" else [79]*3),"inversion "+arm)
        print("OFFLINE mutex",arm,"| L",simple,"| L2",chain)
    print("PASS: fixed serial hashes and selected witnesses only. No new boot or performance result.")
if __name__=="__main__":
    main()

