"""Inspect a trace made by the ordinary rwsem live fixture."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"proj63/route-stage3"))
from audit import inspect
r=inspect(Path(sys.argv[1]).read_text(), "on", "trace")
print("FIFO witnesses",len(r["fifo"]), "reader PI snapshots",len(r["reader_donation_snapshots"]))
if not r["fifo"] or not r["reader_donation_snapshots"]:
    raise ValueError("incomplete trace")
