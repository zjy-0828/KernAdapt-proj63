"""Adversarial offline checks on copies of a valid trace. No guest is run."""
import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from audit import inspect, loader_text, numeric, replay

def check_fail(name, function):
    try:
        function()
    except ValueError as exc:
        print(f"{name}: rejected ({exc})")
        return
    raise RuntimeError(f"{name}: accepted")

def run(matrix, work):
    config = json.loads((matrix / "freeze.json").read_text())
    for entry in config["plans"]:
        if entry["arm"] == "pi" and entry["mode"] == "trace":
            boot = matrix / entry["stem"]
            try:
                inspect(boot,"pi","trace",config)
            except ValueError:
                continue
            break
    else:
        raise ValueError("no valid PI trace control for mutations")
    print("unchanged control:", boot.name)
    original = loader_text(boot / "serial.txt")
    inspect(boot,"pi","trace",config)  # A valid control is required before fault injection.
    lines = original.splitlines()
    event = next(x for x in lines if x.startswith("MUTEX_PI ns=") and " kind=2 " in x)
    subject = re.search(r" lock=([0-9a-f]+)", event).group(1)
    target = [x for x in lines if x.startswith("MUTEX_PI ns=") and f" lock={subject} " in x]
    start = next(x for x in target if " kind=1 " in x)
    got = next(x for x in target if " kind=5 " in x)
    positive = next(numeric(x) for x in lines if "P63ACTION trial=" in x)
    key = positive["lock"]
    def changed_positive(line, operation):
        if not line.startswith("MUTEX_PI ns="):
            return line
        e = numeric(line)
        if e["lock"] != key or e["owner"] != positive["owner"]:
            return line
        if operation == "remove" and e["kind"] == 8:
            return ""
        if operation == "backend" and e["kind"] in (1, 8):
            return re.sub(r"backend=[0-9a-f]+","backend=abcd",line)
        return line
    samples = {
        "wrong-donor": original.replace(event,re.sub(r"donor=\d+","donor=99999",event),1),
        "wrong-backend": original.replace(got,re.sub(r"backend=[0-9a-f]+","backend=abcd",got),1),
        "truncated": original.replace(event,event.split(" after=")[0],1),
        "wrong-owner": original.replace(start,re.sub(r"owner=\d+","owner=99999",start),1),
        "missing-positive": "\n".join(changed_positive(x,"remove") for x in lines)+"\n",
        "false-positive-backend": "\n".join(changed_positive(x,"backend") for x in lines)+"\n",
    }
    source = next((x for x in lines if x.startswith('MUTEX_PI ns=') and
                   f" lock={key:x} " in x and f" owner={positive['owner']} " in x and ' kind=15 ' in x), None)
    if source and config.get("pressure"):
        for field, value, label in [('before', 0, 'missing-generation'), ('result', 0, 'empty-pressure'),
                                    ('after', 0, 'wrong-tick')]:
            samples[label] = original.replace(source, re.sub(rf'{field}=\d+', f'{field}={value}', source), 1)
        stamp = numeric(source)['before']
        publication = next(x for x in lines if x.startswith('MUTEX_PI ns=') and
                           f' before={stamp} ' in x and ' kind=14 ' in x and
                           f" owner={positive['owner']} " in x)
        samples['stale-source-owner'] = original.replace(publication, re.sub(r'owner=\d+', 'owner=0', publication), 1)
        samples['foreign-source-waiter'] = original.replace(publication, re.sub(r'waiter=\d+', 'waiter=0', publication), 1)
    if config.get("interruptible") in ("final","tracing"):
        from interruptible import decode
        parsed, errors = decode(original)
        if errors:
            raise ValueError(errors)
        single = int(re.search(r'P63IC_ADDR single=([0-9a-f]+)', original).group(1),16)
        tasks = {r['role']:r['tid'] for r in parsed['event'] if r['case']=='cancel'}
        def locate(kind, waiter):
            return next(line for line in lines if line.startswith("MUTEX_PI ") and
                        (lambda e: e['kind']==kind and e['lock']==single and e['waiter']==waiter)(numeric(line)))
        ret = locate(13,tasks['H'])
        restored = locate(3,tasks['W'])
        samples.update({
            "wrong-withdrawn-donor": original.replace(restored,restored.replace(f"waiter={tasks['W']} ",f"waiter={tasks['H']} "),1),
            "failed-return-claims-acquired": original.replace(ret,ret.replace('result=-4','result=0'),1),
            "failed-return-changes-owner": original.replace(ret,re.sub(r'after=\d+',f"after={tasks['H']}",ret),1),
            "stale-cancelled-wait": original.replace(ret,ret.replace('before=1 ','before=3 '),1),
            "stale-call-scope": original.replace(ret,ret.replace('before=1 ','before=5 '),1),
            "ambiguous-public-call": original.replace('ambiguous=0','ambiguous=1',1),
            "extra-unrequested-case": original + next(l for l in lines if 'P63 event case=cancel ' in l).replace('case=cancel ', 'case=unknown ') + '\n',
        })
    if config.get("retry") is True:
        rows = [r for r in parsed["event"] if r["case"] == "chain_retry"]
        checkpoints = {(r["role"], r["name"]):r for r in rows}
        h = checkpoints["H","attempt_A"]["tid"]
        l1 = checkpoints["L1","held_A"]["tid"]
        lock_a = int(re.search(r'P63IC_ADDR .*?chain_a=([0-9a-f]+)', original).group(1),16)
        def replace_field(line, field, value):
            changed, count = re.subn(r'(?<!\w)'+field+r'=\S+',field+'='+str(value),line)
            if count != 1 or changed == line:
                raise ValueError(f"ineffective control mutation {field}")
            return original.replace(line,changed,1)
        def checkpoint(role,name):
            return next(x for x in lines if "P63 event case=chain_retry " in x and
                        f' role={role} ' in x and f' name={name} ' in x)
        def event_after(kind, role, name):
            begin = checkpoints[role,name]['ns']
            return min((x for x in lines if x.startswith("MUTEX_PI ") and
                        (lambda e:e['waiter']==h and e['lock']==lock_a and
                         e['kind']==kind and e['ns']>=begin)(numeric(x))),key=lambda x:numeric(x)['ns'])
        ret1 = event_after(13,'H','attempt_A')
        wait2 = event_after(1,'H','retry_attempt_A')
        ret2 = event_after(13,'H','retry_attempt_A')
        renew = event_after(2,'H','retry_attempt_A')
        samples.update({
            "retry-old-wait-survived":replace_field(ret1,"before",3),
            "retry-signal-pending":replace_field(checkpoint("H","signal_cleared"),"value",1),
            "retry-wrong-attempt":replace_field(checkpoint("H","retry_gate"),"value",1),
            "retry-new-thread":replace_field(checkpoint("H","retry_attempt_A"),"tid",l1),
            "retry-false-block":replace_field(checkpoint("H","retry_blocked_A"),"value",0),
            "retry-no-second-wait":original.replace(wait2,"",1),
            "retry-wrong-backend":replace_field(wait2,"backend","abcd"),
            "retry-no-renewal":original.replace(renew,"",1),
            "retry-borrowed-got":replace_field(ret2,"kind",5),
            "retry-wrong-public-owner":replace_field(ret2,"after",l1),
            "retry-stale-public-call":replace_field(ret2,"before",5),
            "retry-lock-still-held":replace_field(checkpoint("H","after_retry_unlock"),"value",h),
            "retry-missing-restoration":replace_field(checkpoint("L1","after_A_unlock"),"eff",19),
        })
    for name,text in samples.items():
        folder = work / name
        folder.mkdir()
        raw = folder / "serial.txt"
        raw.write_text(text)
        meta = json.loads((boot/"boot.json").read_text())
        meta["serial_sha"] = hashlib.sha256(raw.read_bytes()).hexdigest()
        (folder/"boot.json").write_text(json.dumps(meta))
        check_fail(name,lambda: inspect(folder,"pi","trace",config))
    for name in ("duplicate-plan","duplicate-serial"):
        folder=work/name
        shutil.copytree(matrix,folder)
        if name=="duplicate-plan":
            plan=json.loads((folder/"freeze.json").read_text())
            plan["plans"][2]["stem"]=plan["plans"][0]["stem"]
            (folder/"freeze.json").write_text(json.dumps(plan))
        else:
            twins=[folder/x["stem"] for x in config["plans"] if x["arm"]=="pi" and x["mode"]=="off"]
            for fn in ("boot.json","serial.txt"):
                shutil.copyfile(twins[0]/fn,twins[1]/fn)
        if "interruptible" in config:
            freeze_path=folder/"freeze.json"
            (folder/"freeze.sha256").write_text(hashlib.sha256(freeze_path.read_bytes()).hexdigest()+'\n')
        check_fail(name,lambda: replay(folder,work/(name+"-out")))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(args.matrix,Path(tmp))
