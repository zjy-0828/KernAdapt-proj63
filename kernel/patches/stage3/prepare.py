#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build input for the local KernAdapt Linux 6.18 stage-three release review."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
ARCHIVE = "9106a4605da9e31ff17659d958782b815f9591ab308d03b0ee21aad6c7dced4b"
REVIEW = ROOT/"tests/proj63/stage3-lab/team6/format"
SERIES = ROOT/"evidence/proj63/2026-12-20-stage3/team6-source.json"

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda:f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def need(ok, what):
    if not ok:
        raise ValueError(str(what))

def inspect(tree, manifest):
    for name, value in manifest.items():
        need(sha(tree/name) == value, (tree,name))

def apply(tree, order, reverse=False):
    args = ["patch","--batch","--fuzz=0","--no-backup-if-mismatch","-p1",
            "--reverse" if reverse else "--forward"]
    records = []
    for name in (reversed(order) if reverse else order):
        result = subprocess.run(args, cwd=tree, input=(ROOT/name).read_bytes(),
                                stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        text = result.stdout.decode(errors="replace")
        need(not result.returncode and "fuzz" not in text.lower(),(name,text))
        records.append(dict(patch=name,log=text.splitlines()))
    return records

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive",type=Path,default=Path.home()/"proj63-runtime/cache/linux-6.18.tar.xz")
    p.add_argument("--input",choices=("series","review"),default="series")
    p.add_argument("--output",type=Path,help="fresh lab directory, omit to verify stored receipts only")
    a = p.parse_args()
    ref = json.loads(SERIES.read_text())
    r = json.loads((REVIEW/"review.json").read_text())
    order = (HERE/"series").read_text().splitlines()
    need(ref["archive"] == ARCHIVE and len(order) == len(ref["order"]) == 32,"origin")
    for name, entry in zip(order, ref["order"]):
        need(Path(name).name == entry["patch"] and sha(ROOT/name) == entry["sha256"],name)
    single = str((REVIEW/"review.patch").relative_to(ROOT))
    need(sha(ROOT/single) == r["review"] == "94ad3a6630ccfeacbfa6f1a2b3cfb0b999ce5a4555b6915948c01fe15901fcd0",single)
    after = ref["postimage"]
    need(set(after)==set(r["postimage"]) and len(after)==32,"scope")
    changes = [k for k,v in after.items() if r["postimage"][k] != v]
    need(len(changes)==5 and set(changes)==set(r["lexical"]),"layout")
    if a.input=="review":
        order, after = [single], r["postimage"]
    pins = dict(row.split(None,1)[::-1] for row in (HERE/(a.input+".sha256")).read_text().splitlines())
    need(pins==after,"postimage")
    if not a.output:
        print(f"{a.input}: original patch inputs verified, expected {len(after)} files")
        return
    target = a.output.resolve()
    need(not target.exists() and sha(a.archive)==ARCHIVE,"use a new path and the pinned archive")
    tree = target/"linux"
    tree.mkdir(parents=True)
    subprocess.run(["tar","-xJf",str(a.archive),"--strip-components=1","-C",str(tree)],check=True)
    inspect(tree,r["preimage"])
    result = dict(archive=ARCHIVE,route=a.input,patches={n:sha(ROOT/n) for n in order},
                  forward=apply(tree,order),postimage=after)
    inspect(tree,after)
    for directory in ("kernel","include","fs/udf","init"):
        for f in (tree/directory).rglob("*"):
            need(f.suffix not in (".orig",".rej"), f)
    # Only reverse a private copy of the touched files. Leave the prepared tree intact.
    with tempfile.TemporaryDirectory(dir=target) as tmp:
        scratch=Path(tmp)
        for name in after:
            (scratch/name).parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(tree/name,scratch/name)
        result["reverse"] = apply(scratch,order,True)
        inspect(scratch,r["preimage"])
        need({str(k.relative_to(scratch)) for k in scratch.rglob("*") if k.is_file()}
             == set(r["preimage"]),"reverse inventory")
    (target/"receipt.json").write_text(json.dumps(result,indent=2)+"\n")
    print(f"{a.input}: {len(order)} patches, {len(after)} verified files, rollback verified on private copy")

if __name__=="__main__":
    main()

