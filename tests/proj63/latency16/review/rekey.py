"""Cross-check both switch counters in the dedicated owner traces only."""
import csv
from collections import defaultdict
from pathlib import Path
import struct
import sys

out=csv.writer(sys.stdout,lineterminator='\n')
out.writerow('boot id loops n rekey running_after_rekey boosted_running_no_switch no_switch_in_rekey both_switched_in_rekey both_switched_total'.split())
for root in map(Path,sys.argv[1:]):
    trace=root.name
    assert trace in ('trace-owner','trace-wide','trace-rekey','trace-rekey-wide')
    samples=defaultdict(list)
    for v in struct.iter_unpack('<57Q',(root/'rows.bin').read_bytes()):
        i,l,j=v[:3]
        assert i in (2,3) and l in (32000,1600000)
        if j<128:
            continue
        why,_,_,prio,xnv=v[16:21]
        hnv=v[54]
        assert (why & ~16)<15 and j==len(samples[i,l])+128
        gap=bool(why & 16) if 'rekey' in trace else why==4
        both=bool(hnv and xnv)
        neither=not (hnv or xnv)
        samples[i,l].append((gap,why==25,why==25 and prio==19 and neither,
                             gap and neither,gap and both,both))
    assert len(samples)==4
    for (i,l),rows in sorted(samples.items()):
        assert len(rows)==512
        out.writerow((trace,i,l,len(rows),*map(sum,zip(*rows))))
