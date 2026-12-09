"""Recover sampled private PI futex intervals and matched caller CPU from diagnostic UART."""
import argparse
import csv
import hashlib
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

SAMPLES = list(range(0, 128, 16))
DIAGNOSTIC = re.compile(r"-(\d+)\s+\[\d+\]\s+\S+\s+(\d+\.\d+): (.*)")
COLUMNS = ("boot","seq","tid","lock_address","enter_ns","block_ns","wake_ns","switch_in_ns",
           "exit_ns","switch_shape","syscall_wall_ns","pre_block_ns","off_cpu_ns",
           "wake_to_run_ns","post_run_ns","H_lock_cpu_ns","L_owner_cpu_ns",
           "L_wait_W_cpu_ns","L_wait_H_cpu_ns","H_lock_wall_ns","sched_events")

def require(ok, message):
    if not ok:
        raise ValueError(message)

def parse(path):
    raw = path.read_bytes()
    meta = json.loads(path.with_suffix(".json").read_text())
    require(meta["rc"] == 0 and meta["boot"] and meta["sha"] == hashlib.sha256(raw).hexdigest(), f"{path}: boot/hash")
    text = raw.decode(errors="replace").replace("\r","")
    tid = int(re.search(r"^FIXTURE_START .*? H=(\d+) ", text, re.M)[1])
    entries, written = map(int,re.search(r"entries-in-buffer/entries-written: (\d+)/(\d+)",text).groups())
    require(entries == written, f"{path}: lost trace entries")
    cpu = {int(seq):[int(x) for x in values.split()] for seq,values in re.findall(r"^CALLER_CPU seq=(\d+) ([\d ]+)$",text,re.M)}
    walls = {int(seq):int(wall) for seq,wall in re.findall(r"^FIXTURE_ROW mode=1 seq=(\d+) donate=-81 restored=20 wait_ns=(\d+)",text,re.M)}
    require(sorted(cpu) == list(range(0,128,8)) and sorted(walls)==list(range(128)), f"{path}: missing fixture rows")
    intervals = []
    current = None
    parsed_entries = 0
    for line in text.splitlines():
        match=DIAGNOSTIC.search(line)
        if not match:
            continue
        parsed_entries += 1
        emitter,time,event=match.groups()
        ns=int(Decimal(time)*1_000_000_000)
        enter=re.match(r"sys_futex\(uaddr: (0x[0-9a-f]+), op: (0x[0-9a-f]+),",event)
        if int(emitter)==tid and enter:
            require(current is None, f"{path}: missing syscall exit")
            if int(enter[2],16)==0x86:
                current=(enter[1],ns,[])
        elif current is not None:
            addr,start,steps=current
            if int(emitter)==tid and event.startswith("sys_futex ->"):
                require(event=="sys_futex -> 0x0", f"{path}: futex failure")
                intervals.append((addr,start,steps,ns))
                current=None
            elif re.search(rf"sched_wakeup: .* pid={tid} ",event):
                steps.append(("wake",ns))
            elif re.search(rf"sched_switch: .* prev_pid={tid} ",event):
                state=re.search(r"prev_state=(\S+) ",event)
                steps.append(("block" if state and state[1].startswith(("S","D")) else "switch_out",ns))
            elif re.search(rf"sched_switch: .* next_pid={tid} ",event):
                steps.append(("run",ns))
    require(parsed_entries==entries and current is None and len(intervals)==len(SAMPLES) and len({r[0] for r in intervals})==1, f"{path}: incomplete trace/window")
    for seq,(addr,start,steps,end) in zip(SAMPLES,intervals):
        shape=[s for s,_ in steps]
        stamps=[start,*[ns for _,ns in steps],end]
        require(all(a<=b for a,b in zip(stamps,stamps[1:])),f"{path}: reversed time")
        # A wake without a preceding switch-out is possible; a lock can also
        # complete with no matching scheduling event. Keep ambiguous and
        # repeated events losslessly instead of assigning one of them by fiat.
        t={kind:ns for kind,ns in steps if shape.count(kind)==1}
        full=shape==["block","wake","run"]
        label=("switch_out_in" if full else "wake_without_switch" if shape==["wake"]
               else "no_sched_event" if not shape else "+".join(shape))
        yield (path.stem,seq,tid,addr,start,t.get("block"),t.get("wake"),t.get("run"),end,
               label,end-start,
               t["block"]-start if full else None,t["run"]-t["block"] if full else None,
               t["run"]-t["wake"] if full else None,end-t["run"] if full else None,
               *cpu[seq],walls[seq],"|".join(f"{kind}@{ns}" for kind,ns in steps))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    args=parser.parse_args()
    plan=json.loads((args.folder/"plan.json").read_text())
    writer=csv.writer(sys.stdout,lineterminator="\n")
    writer.writerow(COLUMNS)
    for block,group in enumerate(plan["groups"],1):
        for pos,arm in enumerate(group,1):
            writer.writerows(parse(args.folder/f"{block:02}-{pos}-{arm}.serial"))

if __name__=="__main__":
    main()
