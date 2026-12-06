"""Adversarial offline checks on copies of a valid trace. No guest is run."""
import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from audit import inspect, numeric, replay

def check_fail(name, function):
    try:
        function()
    except ValueError as exc:
        print(f"{name}: rejected ({exc})")
        return
    raise RuntimeError(f"{name}: accepted")

def run(matrix, work):
    config = json.loads((matrix / "freeze.json").read_text())
    boot = next(matrix / x["stem"] for x in config["plans"] if x["arm"] == "pi" and x["mode"] == "trace")
    original = (boot / "serial.txt").read_text()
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
        check_fail(name,lambda: replay(folder,work/(name+"-out")))

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix",type=Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        run(args.matrix,Path(tmp))
