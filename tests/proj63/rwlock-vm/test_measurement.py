#!/usr/bin/env python3
"""The unmodified pilot must pass; each targeted evidence mutation must fail."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import shutil
import tempfile

from measurement import replay, sha, write_json


def rejects(pilot, scratch, group, pattern, replacement, label):
    with tempfile.TemporaryDirectory(dir=scratch) as temp:
        path = Path(temp) / "input"
        shutil.copytree(pilot, path)
        serial = path / ("01-" + group + ".serial.txt")
        raw = serial.read_bytes()
        changed, n = re.subn(pattern.encode(), replacement.encode(), raw, count=1)
        if n != 1 or changed == raw:
            raise ValueError(f"pilot lacked {label} marker")
        serial.write_bytes(changed)
        meta_path = path / ("01-" + group + ".json")
        meta = json.loads(meta_path.read_text())
        meta["serial_sha256"] = sha(serial)
        write_json(meta_path, meta)
        with redirect_stdout(io.StringIO()):
            failed = replay(path)
        if not failed:
            raise AssertionError("accepted " + label)
        print("rejected " + label)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot", required=True, type=Path)
    p.add_argument("--scratch", required=True, type=Path)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch) as temp:
        path = Path(temp) / "positive"
        shutil.copytree(args.pilot, path)
        if replay(path):
            raise AssertionError("unmodified pilot failed")
    cases = [
        ("on", r"(case=writer_reader role=L phase=with_waiter[^\n]*? eff=)19", r"\g<1>79", "missing donation"),
        ("on", r"(case=writer_writer role=L phase=released[^\n]*? eff=)79", r"\g<1>19", "missing restoration"),
        ("off", r"(case=writer_writer role=H phase=waiting[^\n]*? evidence=)511", r"\g<1>0", "missing spin evidence"),
        ("on", r"(case=writer_reader role=H phase=waiting[^\n]*? state=)2", r"\g<1>0", "runnable sleeping waiter"),
        ("on", r"(case=readers_writer role=R2 phase=shared[^\n]*? eff=)59", r"\g<1>19", "reader incorrectly boosted"),
        ("on", r"(P63TL_NATIVE op=write_irqsave held=1 irq=)1", r"\g<1>0", "lost native IRQ exclusion"),
        ("on", r"(P63TL_PULSE case=writer_reader active=)1", r"\g<1>0", "missing owner preemption"),
    ]
    for case in cases:
        rejects(args.pilot, args.scratch, *case)


if __name__ == "__main__":
    main()
