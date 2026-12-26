"""Reject changes to the historical paired design. Operate on private copies only."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
base = Path(__file__).resolve().parents[2]

def must_reject(argv, message):
    r = subprocess.run(argv, capture_output=True, text=True)
    if r.returncode == 0 or message not in r.stderr:
        raise RuntimeError((argv, r.returncode, r.stderr[-400:]))
    print("rejected", message)

with tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    shutil.copytree(base/"tests/performance", tmp/"tests/performance")
    archive = tmp/"evidence/log/performance/warm256"
    shutil.copytree(base/"evidence/log/performance/warm256", archive)
    manifest = archive/"evidence-manifest.json"
    bad = json.loads(manifest.read_text())
    items = bad["source"]["serial_files"]
    items[:] = [i for i in items if i["pair"] != 6]
    manifest.write_text(json.dumps(bad))
    test = [sys.executable, str(tmp/"tests/performance/replay-warm256.py")]
    must_reject(test, "six complete")
    items.extend(items[:2])
    manifest.write_text(json.dumps(bad))
    must_reject(test, "six complete")
    src = base/"evidence/log/negative/sqlite-affinity"
    for block in sorted(src.glob("block-*"))[:3]:
        shutil.copytree(block, tmp/"evidence/log/negative/sqlite-affinity"/block.name)
    must_reject(["bash",str(tmp/"tests/performance/replay-placement.sh")],"four SQLite blocks")
