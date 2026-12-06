"""Corrupt one observation at a time in a real on-arm serial."""
import argparse
from pathlib import Path
from judge import audit

def run(raw):
    audit(raw,"on")
    def fault(case,phase,old,new):
        lines=raw.splitlines()
        hits=[i for i,s in enumerate(lines) if f"P63AR case={case} phase={phase} " in s]
        if len(hits)!=1 or old not in lines[hits[0]]: raise RuntimeError("original corruption target missing")
        lines[hits[0]]=lines[hits[0]].replace(old,new)
        return "\n".join(lines)
    tests={
      "simultaneous invented donor":fault("forward","waiting","e1=69","e1=19"),
      "incorrect wait object":fault("forward","one","wait_slot=1","wait_slot=0"),
      "runnable alleged blocked writer":fault("forward","waiting","wcpu=0","wcpu=1"),
      "cancelled writer leaves boost":fault("cancel_both","cancelled","e0=89","e0=19"),
      "null exclusive owner replaced by unknown":fault("forward","waiting","owner=-1","owner=-2"),
      "incorrect overflow progress":fault("capacity","overflow_only","read=1","read=0"),
      "default reader spuriously boosted":fault("plain","waiting","e0=89","e0=19"),
      "missing negative errno":raw.replace("rc=-4 pending=0","rc=0 pending=0",1),
      "missing affinity restoration":raw.replace("affinity_restored=1","affinity_restored=0",1),
      "transferred ordinary hold missing companion":raw.replace("try_read=0 companion=1","try_read=0 companion=0",1),
    }
    for name,damaged in tests.items():
        try:audit(damaged,"on")
        except ValueError as e:print(f"REJECTED {name}: {e}")
        else:raise RuntimeError("corruption escaped: "+name)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("raw",type=Path);a=p.parse_args();run(a.raw.read_text())
