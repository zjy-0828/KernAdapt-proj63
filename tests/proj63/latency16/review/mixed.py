# Recompute mixed participant costs directly from the four complete pilot matrices.
from pathlib import Path
from statistics import median
from collections import defaultdict
from math import ceil
import sys
sys.path.insert(0,'tests/proj63/latency16')
from phases import Row,EXTENDED
print('batch pair id loops H X both all H_first_base H_first_test')
for g in ['aged-m','aged-no-m','early-m','early-no-m']:
 root=Path('results/dec16',g)
 assert (root.parent/(g+"-stats")/"role-pairs.csv").is_file() and len(list(root.glob("*-*/rows.bin")))==16
 d=defaultdict(list)
 for p in sorted(root.glob('*-*/rows.bin')):
  block,arm=p.parent.name.split('-')
  for tup in EXTENDED.iter_unpack(p.read_bytes()):
   r=Row._make(tup)
   if tup[2]<64: continue
   assert r.xtry<r.attempt
   d[arm,int(block),r.id,tup[1]].append((r.got-r.attempt,r.xgot-r.xtry,max(r.xdrop,r.hdone)-r.xtry,max(r.xdrop,r.hdone,r.l0_released,r.mend0)-r.attempt,r.got<r.xgot))
 def q(a,b,i,l,j):
  rows=d[a,b,i,l]
  assert len(rows)==256
  return sorted(r[j] for r in rows)[ceil(len(rows)*.99)-1]
 for pair in (['FR','RA','FA'] if g.startswith('aged') else ['AE','FE']):
  for i in (10,18):
   for l in (1600000,4800000):
    print(g,pair,i,l,*[round(median(100*(1-q(pair[1],b,i,l,j)/q(pair[0],b,i,l,j)) for b in range(1,5)),2) for j in range(4)],*[sum(x[4] for b in range(1,5) for x in d[a,b,i,l]) for a in pair])
