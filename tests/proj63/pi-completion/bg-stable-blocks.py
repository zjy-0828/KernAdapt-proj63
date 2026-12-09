"""Preserve every attempt; repeat a whole block only for a non-TSC clock."""
import json
from pathlib import Path
import re
import subprocess
import sys

root = Path(sys.argv[1])
selection = {}
for i in range(1,7):
    paths=[root/f"block-{i}-stride-{s}" for s in ((1,16) if i%2 else (16,1))]
    for attempt in range(4):
        current=[p if attempt==0 else p.with_name(p.name+f"-attempt-{attempt}") for p in paths]
        for base,folder in zip(paths,current):
            plan=json.loads((base/"plan.json").read_text())
            if not folder.exists():
                first=next(base.glob("01-1-*.json"))
                args=json.loads(first.read_text())["argv"]
                lab=root.parent
                cmd=[sys.executable,str(Path(__file__).with_name("boot.py")),
                     "--lab",str(lab),"--base",str(lab/"phase4-sql.N1z0Nk/root.cpio"),
                     "--generator",str(lab/"http-epoll.jyRXpu/frozen-inputs/db/build-native/usr/gen_init_cpio"),
                     "--kernel",args[args.index("-kernel")+1],"--out",str(folder),"--settle-clock","--groups",plan["groups"][0]]
                for line in (base/"list").read_text().splitlines():
                    _,name,path,*_=line.split()
                    if name!="/init": cmd.extend(["--"+name[1:],path])
                subprocess.run(cmd,check=True)
        good=True
        for folder in current:
            logs=list(folder.glob("*.serial"))
            assert len(logs)==2
            for log in logs:
                assert json.loads(log.with_suffix(".json").read_text())["boot"]
                good &= re.findall(r"GUEST_CLOCK (?:before|after) (\S+)",log.read_text())==["tsc","tsc"]
        if good:
            selection.update({p.name:q.name for p,q in zip(paths,current)})
            break
    else: raise RuntimeError(f"clock eligibility exhausted at block {i}")
(root/"clock-eligible.json").write_text(json.dumps(selection,indent=2))
