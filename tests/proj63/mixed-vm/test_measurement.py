#!/usr/bin/env python3
"""Corrupt one field in a real pilot copy and require replay to reject it."""
import argparse
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import shutil
import tempfile

from measurement import analyze, sha, write_json


def scenario(arm, case, kind, key, value, field, wrong, label):
    return arm, dict(case=case, kind=kind, key=key, value=value, field=field, wrong=wrong), label


CASES = [
    scenario("11", "mutex_rwsem", "P63M", "phase", "chain", "e2", "59", "lost transitive donation"),
    scenario("11", "rwsem_mutex", "P63M", "phase", "middle", "bl1", "0", "wrong inner mutex blocker"),
    scenario("11", "rwsem_mutex", "P63M", "phase", "chain", "blh", "0", "wrong outer reader blocker"),
    scenario("11", "cancel", "P63M", "phase", "cancelled", "e2", "19", "stale high donor after cancellation"),
    scenario("11", "cancel", "P63M_ACT", "event", "cancel_eintr", "rc", "0", "cancel returned success"),
    scenario("11", "mutex_rwsem", "P63M", "phase", "transfer", "o2", "0", "inner handoff owner missing"),
    scenario("11", "rwsem_mutex", "P63M", "phase", "released", "hread", "0", "reader acquisition missing"),
    scenario("00", "mutex_rwsem", "P63M", "phase", "chain", "e2", "19", "spurious donation in control"),
    scenario("01", "mutex_rwsem", "P63M", "phase", "chain", "e2", "19", "PI crossed disabled outer edge"),
    scenario("10", "rwsem_mutex", "P63M", "phase", "chain", "e2", "19", "reverse PI crossed disabled outer edge"),
    scenario("11", "mutex_rwsem", "P63M_ACT", "event", "wait_d2", "seq", "101", "lost actor sequence"),
]


def mutate(path, spec):
    old = path.read_bytes()
    lines = old.splitlines(keepends=True)
    matches = [i for i, line in enumerate(lines)
               if all(re.search(rb"\b" + re.escape(term.encode()) + rb"(?=\s|$)", line)
                      for term in (spec["kind"], "case=" + spec["case"], f"{spec['key']}={spec['value']}"))]
    if len(matches) != 1:
        raise ValueError(f"expected one marker for {spec}")
    i = matches[0]
    pattern = rb"(?<=\s)" + re.escape(spec["field"].encode()) + rb"=\S+"
    lines[i], n = re.subn(pattern, f"{spec['field']}={spec['wrong']}".encode(), lines[i])
    changed = b"".join(lines)
    if n != 1 or changed == old:
        raise ValueError("negative test did not alter exactly one value")
    path.write_bytes(changed)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--pilot", type=Path, required=True)
    p.add_argument("--scratch", type=Path, required=True)
    args = p.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch) as temp:
        path = Path(temp) / "positive"
        shutil.copytree(args.pilot, path)
        if analyze(path):
            raise AssertionError("unmodified reference failed")
    arms = json.loads((args.pilot / "run.json").read_text())["arms"]
    for arm, spec, label in CASES:
        if arm not in arms:
            continue
        with tempfile.TemporaryDirectory(dir=args.scratch) as temp:
            out = Path(temp) / "negative"
            shutil.copytree(args.pilot, out)
            raw = out / f"01-{arm}.serial.txt"
            mutate(raw, spec)
            meta = out / f"01-{arm}.json"
            data = json.loads(meta.read_text())
            data["serial_sha256"] = sha(raw)
            write_json(meta, data)
            with redirect_stdout(io.StringIO()):
                rejected = analyze(out)
            if not rejected:
                raise AssertionError("accepted corrupted sample: " + label)
            print("rejected " + label)


if __name__ == "__main__":
    main()
