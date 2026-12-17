"""Collect the direction-finding experiments, preserving the original arm letters."""
from pathlib import Path
from hashlib import sha256
import argparse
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


AFTER_REFRESH={
    'order': ('ordinary-order5', 'only-idle-order5', 'polling-order5'),
    'assist': ('idle-assist-pilot','chain-assist-pilot','dispatch-compare','peer-default','peer-window'),
    'selection': ('select-default','select-window','join-default','join-window'),
    'budget': ('budget-ordinary','budget-poll'),
    'notify': ('notify-ordinary','notify-poll'),
    'rekey': ('rekey-ctrl','rekey-xm'),
    'stretch': ('stretch-ctrl','stretch-xm'),
    'owner': ('owner-ordinary','owner-xm'),
    'retire': ('retire-ordinary','retire-poll'),
    'handoff': ('count-cross','spin-handoff','spin-handoff-xm','gate-poll','guard-exit'),
    'mixed': ('aged-m','aged-no-m','early-m','early-no-m'),
}


def collect(dest,batch=None):
    dest.mkdir(exist_ok=True,parents=True)
    index=[]
    pairs=[]
    fingerprints=[]
    names=AFTER_REFRESH[batch] if batch else PILOTS
    extra={k:[] for k in ('levels','role-levels','role-pairs')}
    for name in names:
        root=LAB/name
        stats=LAB/(name+'-stats')
        for path in (root/'plan.json',root/'outcomes.jsonl',stats/'paired.csv',
                     stats/'levels.csv',stats/'boots.csv'):
            fingerprints.append(f'{sha256(path.read_bytes()).hexdigest()}  {path.relative_to(LAB)}')
        plan=json.loads((root/'plan.json').read_text())
        if batch:
            results=[json.loads(line) for line in (root/'outcomes.jsonl').read_text().splitlines()]
            expected=[f'{i:02d}-{arm}' for i,arms in enumerate(plan['order'],1) for arm in arms]
            audit=json.loads((stats/'audit.json').read_text())
            if ([(b['name'],b['rc']) for b in results] != [(n,0) for n in expected]
                    or len(expected)!=16 or audit['plan']!=plan or audit['failures']
                    or any(not b['rows_ok'] for b in audit['boots'])
                    or [Path(b['path']).name for b in audit['boots']]!=expected):
                raise ValueError(name+' incomplete pilot, inspect original outcomes')
            for boot in audit['boots']:
                for f,digest in boot['sha256'].items():
                    fingerprints.append(f"{digest}  {name}/{Path(boot['path']).name}/{f}")
            for key in extra:
                with (stats/(key+'.csv')).open() as f:
                    extra[key].extend(dict(study=name,**r) for r in csv.DictReader(f))
            for src in ['images.json','checked.csv','timestamps.csv.gz','role-levels.csv','role-pairs.csv']:
                p=stats/src
                fingerprints.append(f'{sha256(p.read_bytes()).hexdigest()}  {p.relative_to(LAB)}')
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
    if batch:
        for key,rows in extra.items():
            export(dest/(key+'.csv'),rows)
    print(len(names),'pilots,',len(index),'arms,',len(pairs),'metrics')


if __name__=='__main__':
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('batch',nargs='?',choices=AFTER_REFRESH)
    batch=args.parse_args().batch
    root=ROOT/'evidence/proj63/2026-12-16-latency/pilots'
    collect(root/batch if batch else root,batch)
