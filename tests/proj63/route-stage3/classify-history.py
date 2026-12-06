#!/usr/bin/env python3
"""Describe event intervals relative to the logged sched_ext fallback in historical boots."""
import argparse,csv,re,json
from decimal import Decimal
from pathlib import Path
def classification(start,end,fall,online):
 if start is None:return "no measurement"
 if fall is None:return "online through end check" if online else "unverified"
 # Printk timestamps have microsecond precision and use the kernel print clock.
 # Nearby markers are indeterminate rather than assuming atomic timestamps.
 if end+2_000_000<fall:return "before logged fallback"
 if start-2_000_000>fall:return "after logged fallback"
 return "crossing or near logged fallback"
def main(base,out):
 rows=[]
 for p in sorted(base.glob("*/serial.txt")):
  t=p.read_text(errors="strict");online="state=enabled ops=lockcoop" in next((v for v in t.splitlines() if "STAGE3_AFTER " in v),"")
  fault=re.search(r'\[\s*(\d+\.\d+)\] sched_ext: BPF scheduler "lockcoop" disabled \(runnable task stall\)',t)
  fall=int(Decimal(fault[1])*1_000_000_000) if fault else None
  spans={k:[] for k in ("solo_read","solo_write","high","equal","mixed","equal_paced","mixed_paced")}
  for l in t.splitlines():
   if "P63AP " not in l:continue
   w=l.split("P63AP ",1)[1].split()
   if w[0]=="S":spans["solo_"+w[1]].append((int(w[3]),int(w[4])))
   if w[0]=="L":spans["high"].append((int(w[2]),max(int(w[5]),int(w[9]))))
   if w[0]=="LR":spans["high"].append((int(w[3]),int(w[6])))
   if w[0]=="F":spans[w[1]].append((int(w[2]),int(w[4])))
  for k,values in spans.items():
   low=min((lo for lo,hi in values),default=None);high=max((hi for lo,hi in values),default=None)
   rows.append(dict(boot=p.parent.name,phase=k,records=len(values),first_ns=low,last_ns=high,logged_fallback_ns=fall,after_check_online=int(online),classification=classification(low,high,fall,online)))
 with out.open("w",newline="") as f:
  w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
if __name__=="__main__":
 a=argparse.ArgumentParser();a.add_argument("boots",type=Path);a.add_argument("output",type=Path);p=a.parse_args();main(p.boots,p.output)
