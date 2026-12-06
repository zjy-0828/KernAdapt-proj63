#!/usr/bin/env python3
"""Verify semantic error detection using copies of a real, passing guest pair."""
import contextlib
import io
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

from measurement import analyze, sha, write_json


def main(pilot):
    if analyze(pilot):
        raise ValueError("supply a passing control run")
    faults = {
        "no boost": (r"(case=writer_reader event=with_high role=L [^\r\n]*?eff=)19", r"\g<1>79"),
        "no release deboost": (r"(case=writer_writer event=released role=L [^\r\n]*?eff=)79", r"\g<1>19"),
        "no fallback donor": (r"(case=cancel event=after_high_cancel role=L [^\r\n]*?eff=)39", r"\g<1>79"),
        "false reader donation": (r"(case=readers event=with_writer role=R1 [^\r\n]*?eff=)79", r"\g<1>19"),
        "cancel returned success": (r"(case=cancel event=interrupted role=H [^\r\n]*?value=)-4", r"\g<1>0"),
        "two writer holders": (r"(case=writer_writer event=entered role=H [^\r\n]*?writers=)1", r"\g<1>2"),
        "missing downgrade": (r"case=downgrade event=downgraded", "case=downgrade event=other"),
        "duplicate event": (r"(P63RW case=nonowner event=nonowner_put [^\r\n]*)", r"\g<1>\n\g<1>"),
        "guest warning": (r"P63_POWEROFF", "WARNING: CPU: 1 PID: 50\nP63_POWEROFF"),
    }
    for name, (pattern, replacement) in faults.items():
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "copy"
            shutil.copytree(pilot, out)
            raw = out / "01-on.serial.txt"
            changed, count = re.subn(pattern, replacement, raw.read_text(), count=1)
            if count != 1:
                raise AssertionError(f"missing mutation target: {name}")
            raw.write_text(changed)
            meta_path = out / "01-on.json"
            meta = json.loads(meta_path.read_text())
            # Recompute the digest so the semantic checker itself has to fail.
            meta["serial_sha256"] = sha(raw)
            write_json(meta_path, meta)
            with contextlib.redirect_stdout(io.StringIO()):
                failed = analyze(out)
            if not failed:
                raise AssertionError(f"undetected: {name}")
            print(f"rejected: {name}")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
