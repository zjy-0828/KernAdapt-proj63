"""Recompute current cold boots in scratch space without rewriting receipts."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
root = Path(__file__).resolve().parents[2]
lib = root / "tests/proj63"
sys.path.insert(0,str(lib / "route-stage3"))
from audit import inspect

def replay(folder, script, csv, mixed=False):
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp) / "trial"
        shutil.copytree(root/"evidence/log"/folder, scratch, ignore=shutil.ignore_patterns("*.csv"))
        cmd = [sys.executable, "-B", str(lib/script)]
        cmd += ["--replay", "--out", str(scratch)] if mixed else [str(scratch)]
        subprocess.run(cmd,check=True)
        for table in csv:
            if (scratch/table).read_bytes() != (root/"evidence/log"/folder/table).read_bytes():
                raise ValueError(str(folder)+"/"+table)

replay("mutex/cold-off-on", "mutex-vm/analyze.py", ["boots.csv","samples.csv","summary.csv"])
for origin in ("measurement","container-boot"):
    replay("mixed/docker-11/"+origin, "mixed-vm/measurement.py",
           ["actions.csv","snapshots.csv","summary.csv"], True)
r = inspect((root/"evidence/log/rwsem/cold-on/serial.txt").read_text(),"on","trace")
if not r["reader_donation_snapshots"] or not r["fifo"]:
    raise ValueError("missing writer or reader PI witness")
print("rwsem PI snapshots",len(r["reader_donation_snapshots"]))
