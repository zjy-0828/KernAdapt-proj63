"""Collect the direction-finding experiments, preserving the original arm letters."""
from pathlib import Path
from hashlib import sha256
import json
import csv
from statistics import median
from candidate import LAB,ROOT

PILOTS=('np1 cross1 cross2 local1 fourth1 screen5 screen6 assistpilot1 assistpilot2 '
        'assistpilot3 assistpilot4 mixpilot1 assistpilot5 pending1 apic1 wake1 quarter1 '
        'direct1 chain1 irq1 order1 retire1 single1 mirror1 layout1 readers1 dispatch1 '
        'release1 writers1').split()


def export(dest,rows):
    with dest.open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def collect(dest):
    dest.mkdir(exist_ok=True,parents=True)
    index=[]
    pairs=[]
    fingerprints=[]
    for name in PILOTS:
        root=LAB/name
        stats=LAB/(name+'-stats')
        for path in (root/'plan.json',root/'outcomes.jsonl',stats/'paired.csv',
                     stats/'levels.csv',stats/'boots.csv'):
            fingerprints.append(f'{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(LAB)}')
        plan=json.loads((root/'plan.json').read_text())
        for arm,image in plan['images'].items():
            directory=Path(image).parent
            variant=directory/'candidate.json'
            manifest=json.loads(variant.read_text()) if variant.is_file() else {}
            index.append(dict(study=name,arm=arm,blocks=len(plan['order']),
                         image=directory.relative_to(LAB),image_sha256=plan['sha256'][arm],
                         series=','.join(k[:2] for k in manifest.get('patches',{})),
                         us=manifest.get('us'),params=plan['params']))
        with (stats/'paired.csv').open() as f:
            for r in csv.DictReader(f):
                values=list(map(float,r['each_pct'].split()))
                if (int(r['blocks'])!=len(plan['order']) or len(values)!=len(plan['order'])
                    or median(values)!=float(r['median_pct'])):
                    raise ValueError((name,r))
                pairs.append(dict(study=name,**r))
    export(dest/'arms.csv',index)
    export(dest/'paired.csv',pairs)
    (dest/'source.sha256').write_text('\n'.join(fingerprints)+'\n')
    print(len(PILOTS),'pilots,',len(index),'arms,',len(pairs),'metrics')


if __name__=='__main__':
    collect(ROOT/'evidence/proj63/2026-12-16-latency/pilots')
