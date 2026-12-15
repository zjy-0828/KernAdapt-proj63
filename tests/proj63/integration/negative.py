"""Only use real fixed receipts and in-memory negative controls; no process or guest allowed."""
import contextlib
import io
import json
import os
import re
import stat
from types import SimpleNamespace
from pathlib import Path
import runpy
import sys
from unittest.mock import patch

def forbid(event, args):
    if event == "open" and args[2] & (os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_RDWR):
        raise AssertionError("offline test attempted to write")
    if event in {"subprocess.Popen", "os.exec", "os.system", "os.posix_spawn"}:
        raise AssertionError("offline test attempted to spawn a process")

if __name__ != "__main__":
    raise RuntimeError("run this standalone offline audit using Python -IB")
sys.addaudithook(forbid)
demo = runpy.run_path(str(Path(__file__).with_name("demo.py")))
if not __debug__:
    raise RuntimeError("run without -O")
kit, wsl, cold = demo["P0"], demo["DATA"] / "wsl", demo["DATA"] / "guest"
g = demo["load"](kit)
state = json.loads((cold / "status.json").read_bytes())

def reject(fn, *args):
    try:
        fn(*args)
    except (ValueError, FileNotFoundError, SystemExit):
        return
    raise AssertionError("did not reject: " + fn.__name__)

with contextlib.redirect_stderr(io.StringIO()):
    for action in ([], ["live"], ["replay"], ["synthetic"]):
        with patch.object(sys, "argv", ["demo.py", *action]):
            reject(demo["main"])

with contextlib.redirect_stdout(io.StringIO()) as result:
    demo["history"](g, wsl, cold)
text = result.getvalue()
assert "OFFLINE mutex off" in text and "OFFLINE mutex on" in text and "OFFLINE Mixed11" in text
assert "OFFLINE ARCHIVE | cloud" in text and "LIVE P0" not in text
assert all(k in text for k in ("6 cases", "3 cases", "2 cases", "L253 eff=79",
                               "L226 eff=19", "L252 eff=120"))

reject(demo["pin"], kit, demo["WSL"])
for original, mode in zip(state["passed"], g["MODES"], strict=True):
    token = original["uuid"]
    raw = (cold / "evidence" / original["mode"] / "serial.txt").read_bytes()
    inspect = demo["inspect"]
    reject(inspect, g, mode, token, raw, {token})
    reject(inspect, g, mode, token, raw.replace(token.encode(), b"invalid"), set())
    reject(inspect, g, mode, token, raw + b"\nWARNING\n", set())
    reject(inspect, g, mode, token, raw.replace(b" eff=19 ", b" eff=20 "), set())
    reject(demo["witnesses"], mode, raw + raw)

# Missing build and an already occupied output must fail BEFORE child dispatch.
missing = cold.parent / "deliberately-absent-demo-output"
assert not missing.exists()
with contextlib.redirect_stdout(io.StringIO()) as blocked:
    reject(demo["p0"], g, kit, cold, missing, state["kernel"], True)
    reject(demo["p0"], g, kit, cold, cold, state["kernel"], True)
    reject(demo["p0"], g, kit, cold, missing, "not-a-sha", True)
    reject(demo["p0"], g, kit, cold, missing, state["kernel"], False)
assert not blocked.getvalue() and not missing.exists()
print("OK: 2 archive groups / 6 retained serials; 24 negative checks. No process or new boot.")

# Sealed ABBA is a separate, fixed archive. All faults below are memory-only.
with patch.object(sys, "argv", ["demo.py", "replay-rwsem-abba"]), contextlib.redirect_stdout(io.StringIO()) as result:
    demo["main"]()
title, *rows = result.getvalue().splitlines()
assert title.startswith("OFFLINE REPLAY | ordinary rwsem only |") and "no new boot" in title
assert [row.split(" | ")[0] for row in rows] == ["01-off", "02-on", "03-on", "04-off"]
assert [[int(v) for v in re.findall(r"eff=(\d+)", row)] for row in rows] == [
    [79]*5, [79,39,19,39,79], [79,39,19,39,79], [79]*5]
assert "L225 eff=79" in rows[0] and "L230 eff=19" in rows[1]

def blocked_abba():
    with contextlib.redirect_stdout(io.StringIO()) as output:
        reject(demo["replay_abba"])
    assert not output.getvalue()

real_list, real_read, real_stat = Path.iterdir, Path.read_bytes, Path.lstat
for folder, extra in (("rwsem-abba-once", "other"), ("control", "stop"), ("evidence", "other"),
                      ("evidence", None)):  # only draft remains, no actual seal
    def altered(d):
        for f in real_list(d):
            if extra or d.name != folder or f.name != "seal.json":
                yield f
        if d.name == folder and extra:
            yield d / extra
    with patch.object(Path, "iterdir", altered):
        blocked_abba()

batch = demo["DATA"] / "abba/rwsem-abba-once"
for target, change in (
        ("plan.json", lambda b: b+b" "), ("seal.json", lambda b: b+b" "),
        ("rwsem-abba-external-review.json", lambda b: b+b" "),
        ("rwsem-abba-outer-receipt.json", lambda b: b+b" "),
        ("02-on.observed", lambda b: b+b" "),
        ("02-on.json", lambda b: b.replace(b'"arm":"on"', b'"arm":"off"')),
        ("03-on.json", lambda b: b.replace(b'"image":"', b'"image":"0')),
        ("01-off.serial", lambda b: b.replace(b"proj63.audit=", b"proj63.alt=")),
        ("04-off.serial", lambda b: real_read(batch / "evidence" / "01-off.serial"))):
    def changed(f):
        original = real_read(f)
        return change(original) if f.name == target else original
    with patch.object(Path, "read_bytes", changed):
        blocked_abba()

for target, field, value in (("seal.json", "st_nlink", 2), ("01-off.serial", "st_mode", stat.S_IFLNK),
                             ("probe.read", "st_mode", stat.S_IFLNK), ("04-off.observed", "st_nlink", 2)):
    def wrong_member(f):
        s = real_stat(f)
        if f.name != target:
            return s
        mock = SimpleNamespace(st_mode=s.st_mode, st_nlink=s.st_nlink, st_ino=s.st_ino, st_size=s.st_size)
        setattr(mock, field, value)
        return mock
    with patch.object(Path, "lstat", wrong_member):
        blocked_abba()

reject(demo["replay_abba"], batch.parent)  # Never treat a portable copy as the original site.
for target in ("off/.config", "pair.json", "original.sha256", "01-off.accepted", "probe.read"):
    real_open = Path.open
    def wrong_binding(f, mode="r", *args, **kwargs):
        stream = real_open(f, mode, *args, **kwargs)
        if mode == "rb" and f.as_posix().endswith("/" + target):
            with stream:
                return io.BytesIO(stream.read() + b"!")
        return stream
    with patch.object(Path, "open", wrong_binding):
        blocked_abba()
print("OK: ABBA 4 x 6; 17 portable mutations + 6 site and input binding checks rejected.")

# Exercise the new selector with a real absent build. No version subprocess, mkdir or fallback.
with patch.object(sys, "argv", ["demo.py", "preflight-p0", str(cold), str(missing),
                                state["kernel"]]), contextlib.redirect_stdout(io.StringIO()) as diag:
    reject(demo["main"])
assert "PREFLIGHT ONLY" in diag.getvalue() and "qemu-system-x86_64:" in diag.getvalue()
assert "STATIC CHECKS ONLY" not in diag.getvalue() and not missing.exists()

# Virtual inventory only: all entries present except bzImage; no synthesized build receipts.
fake = missing / "tree"
image_file = fake / "obj" / g["BIN"]
real_file, real_dir = Path.is_file, Path.is_dir
for absent in (image_file, None):
    def mock_file(f):
        return f != absent if f.is_relative_to(fake) else real_file(f)
    with patch.object(Path, "is_file", mock_file), patch.object(
            Path, "is_dir", lambda f: f == fake / "linux-6.18" or real_dir(f)):
        expected = ["obj/" + g["BIN"]] if absent else []
        assert demo["missing_p0"](g, fake) == expected
        with contextlib.redirect_stdout(io.StringIO()) as diag:
            try:
                demo["preflight_p0"](g, kit, fake, missing.parent / "unused-output", state["kernel"])
            except ValueError as err:
                reason = str(err).split("; ")[0]
                if absent:
                    assert reason == "missing or linked build inputs: obj/" + g["BIN"]
                else:
                    assert reason.startswith(("build checks failed:", "live kit requires Python 3.11+"))  # Presence alone cannot pass.
            else:
                raise AssertionError("accepted unverified build")
        assert "STATIC CHECKS ONLY" not in diag.getvalue()
print("OK: preflight rejected real absent tree, isolated missing image and presence-only mock.")
