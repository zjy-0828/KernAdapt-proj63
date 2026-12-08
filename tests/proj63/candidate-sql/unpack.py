"""Restore exact study inputs and boot logs from the in-tree evidence archives."""
import argparse
import gzip
import hashlib
import json
import shutil
import tarfile
from pathlib import Path

def digest(path):
    with path.open("rb") as src:
        h=hashlib.sha256()
        for chunk in iter(lambda: src.read(1024*1024),b""):
            h.update(chunk)
    return h.hexdigest()

def main(e, out):
    out.mkdir(exist_ok=False)
    # Only regular CSV, JSON, serial or log files from this evidence collection.
    for archive_path in (e/"runs.tar.gz",e/"console-fix.tar.gz"):
        with tarfile.open(archive_path,"r:gz") as archive:
            for m in archive:
                dest=(out/m.name).resolve()
                if not dest.is_relative_to(out.resolve()) or not m.isfile():
                    raise ValueError(m.name)
                dest.parent.mkdir(exist_ok=True,parents=True)
                with archive.extractfile(m) as source, dest.open("xb") as target:
                    shutil.copyfileobj(source,target)
    base=e.parent/"2026-12-07-phase4-sql/root.cpio.gz"
    for folder in (p for p in out.iterdir() if (p/"plan.json").is_file()):
        plan=json.loads((folder/"plan.json").read_text())
        if "cpio" not in plan: # Legacy A-D controls already have a separate replay.
            continue
        overlay=e/("overlay-"+plan["cpio"]+".gz")
        target=folder/"input.cpio"
        with target.open("xb") as f:
            for src in (base,overlay):
                with gzip.open(src,"rb") as s:
                    shutil.copyfileobj(s,f)
        if digest(target)!=plan["cpio"]:
            raise ValueError("initramfs hash mismatch: "+folder.name)

if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence",type=Path)
    parser.add_argument("out",type=Path)
    args=parser.parse_args()
    main(args.evidence,args.out)
